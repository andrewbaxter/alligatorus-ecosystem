"""js-es2020.atz: JavaScript target, typed: every value has one js type, and everything the generated code uses from
its runtime (globals, functions, constructors, object members) is declared with a type. No runtime checks.

Types: `number` and `bigint` (js's two numeric primitives, with js's operators: `/` divides as floats, the bitwise
operators work as js defines them, `>>>` is number-only), `bool`, `string` (`+`, comparisons, `length`), `null` and
`undefined` (their value is `() as js.null`), `void` (a function's absent result), `any` (a value of any js type,
what a handle table holds: every js value converts into it with `as`; out of it only the named conversion
`any_cast{value, to}`, unchecked; `===` compares identities); the const functions `fn{params:
(T, ...), ret}`, `ctor{params, ret}` (a call is `new`), `array{elem}` (`length`, `a[i]`, `push`, `iter`; a tuple
converts to an array literal), `object{name}` (a nominal object type, identified by its name; `members{object,
fields, methods}` declares its members, so declarations can refer to each other; `index{object, elem}`, after them,
makes its values indexed by a number, `o.at(i)` the place `o[i]` as an array's (a typed array); a record with
exactly its fields converts to an object literal; a method value keeps its receiver as `this`), `union{k: T, ...}` (an
untagged union whose members have distinct runtime tags; `match` tests `typeof`/`=== null`/...), `tagged{k: T, ...}` (a
tagged union, the object `{tag, value}`; `tagged_declare{name}` then `tagged_impl{ty, variants}` for a named one that
may contain itself: `variant{ty, name}` is a variant's constructor, `match` compares the tag; an
option is the tagged union of `some` and `none`), `method_ref{object, name}` (an object type's method called with
the receiver first, `S.m((x, a))` is `x.m(a)`: an interface is an object type with methods) and `impl{name, object,
inner, methods}` (an implementation of an object type's methods over an inner value, each a staged body compiled to
a function dependency; `impl_new{ty}` its constructor, the value an object literal converting to `object`).
`global_fn{name, ty}`, `var_fn{mod, name, ty}` and `func_fn{mod, name, params, ty, body}` define and declare values;
`func_declare{name, params, ty}` declares a module-free function dependency whose body `func_impl{dep, body}` gives
later (so bodies can call each other and themselves), defined in a module where it is first used; `data_dep{name, ty,
values}` is constant data as a module-free dependency, the typed array `ty` (`uint8array.type`, `int32array.type`, or
another declared typed array object) of the integers `values`, a module-level `const` defined once in a module where
it is first used, every use that same array. `as` converts
losslessly (constants, members into unions, anything into `any`); `b.wrap(bigint)`, `x.to_float(number)` and
`n.trunc(bigint)` convert between the numbers. `gen_fn{mod, name, params, ty, loc, gen}` defines a function whose
body `gen` (a callable: its function aspect) makes from the parameters, handed to it as one tuple code value: the
shape of such a body is the generator's to decide (a library building glue over a spec builds its calls from lists).

Every call and `new` lands in a fresh `var`; a binding of such a value is that variable itself (no copy), while a
binding of any other expression copies it into a fresh `var`; operators, fields and literals are pure expressions.
A binding reads as its variable, a place (`set` assigns it). Names: functions, variables and temporaries are minted
per module (`hint$n`).

A `return` to a block exits with `break`: the block's landing is a marker statement, and when a region's statements
(a function body, an `if`/`match` arm or condition, a loop body) are laid out, everything from the region's start to
the marker is wrapped in a labeled block, `$Ln: { ... }`, as the wat target opens its `block`s. The wrap can take in
variables the code after the block uses, so they are `var`s (function scoped) rather than block scoped `const`s.
A block's runtime result is carried to its landing in a variable named after the landing's label (`$Lnv`): each
exit assigns it, the landing reads it. Exceptions: a guarded region is a js `try` whose `catch` transfers the exception
to its landing's labeled block (`_exc_hooks`, `_try_hook`); panics are `Panic$`, rethrown by every catch.

The module's text is a `jtext`: the lines and, parallel, the source location each maps to (an option: none for
text with no source location), two primitive lists (a unit of any size exports as a few artifacts); the render
resolves the locations' frames, joins the lines and writes the source map (one segment per framed line) as JSON.
"""

from .. import target_mb as tm

from .. import target_mb
from ..core import errs, srcmap, values
from ..target_mb import (
    bind_value_aspects,
    er_cve_t,
    er_str_t,
    module_must,
    indent_of,
    bind_fresh_impl,
    a,
    acc,
    accessor,
    and_b,
    as_object,
    asp_id,
    asp_iface,
    bim,
    bim0,
    binding_drop_body,
    body,
    bool_t,
    can_cast_from_self,
    cast_from_self,
    cast_to_panic,
    cast_value,
    code_none,
    code_t,
    const_eval_in,
    count_let,
    count_loop,
    cv_no,
    cv_of,
    cve_code,
    cve_ended,
    cve_has,
    cve_t,
    cve_type,
    cve_value,
    def_iface,
    def_obj,
    dfalse,
    err_cve,
    fn_impl,
    graft,
    has,
    has_b,
    hf,
    hf_rec,
    in_,
    int_t,
    is_const,
    is_equal,
    is_target_code,
    loc,
    loc_t,
    lookup,
    lookup_v,
    lt,
    lv,
    marker_type,
    method,
    mk,
    mk_arg,
    no_cast_to,
    num,
    ok_cve,
    op_id,
    op_iface,
    or_b,
    outer,
    push,
    reinterpret,
    ret_m,
    self_type,
    src_type,
    str_,
    structural_exits,
    t,
    target_drop_body,
    to_str,
    ty,
    ty_desc,
    type_aspect,
    type_can_cast_from,
    unwrap_cve_m,
    unwrap_m,
    xx,
    xx_t,
    deferred_m,
    errs_fn,
)

TARGET = "js"

JGFN_KINDS = [
    "global_fn",
    "func_fn",
    "gen_fn",
    "var_fn",
    "h_fn",
    "h_ctor",
    "fn",
    "ctor",
    "array",
    "record",
    "record_declare",
    "record_impl",
    "object",
    "members",
    "index",
    "union",
    "tagged",
    "tagged_declare",
    "tagged_impl",
    "variant",
    "method_ref",
    "impl",
    "impl_new",
]
# The const functions over constants: the kinds making types, and the callables `variant` (a tagged union's
# constructor), `method_ref` (an object type's method, called with the receiver) and `impl_new` (an implementation's
# constructor); the others are declarations (host functions).
TYPE_KINDS = [
    "fn",
    "ctor",
    "array",
    "record",
    "record_declare",
    "record_impl",
    "object",
    "members",
    "index",
    "union",
    "tagged",
    "tagged_declare",
    "tagged_impl",
    "variant",
    "method_ref",
    "impl",
    "impl_new",
]
# Host functions making types from host values (types computed at runtime, lists): what a library building glue over
# a spec uses where the const factories want constants (`h_fn` beside them, declared with the declarations).
HOST_TYPE_FNS = [
    "h_object",
    "h_array",
    "h_union",
    "h_members",
    "h_tagged",
    "h_tagged_declare",
    "h_tagged_impl",
    "h_record_declare",
    "h_record_impl",
    "h_variant",
]
# The dependencies' host functions: a function dependency's (`_fdep_type`), declared first, given its body later, and
# constant data's (`_ddep_type`).
DEP_FNS = ["func_declare", "func_impl", "data_dep"]


def _fn_def(e, out, name, arg_type, ret):
    return target_mb.fn_def(e, out, TARGET, name, arg_type, ret)


def fn_t(e, js, params, ret, throws=None):
    """For builders over the js target: `js.fn{params, ret[, throws]}` over the constant types `params` (a Python
    list) and `ret`, `js` the expression of the target's module value where the call sits (`e.v("js")` at the
    module level, lowered inside a body)."""
    fields = [e.p("params", e.tup(*params)), e.p("ret", ret)]
    if throws is not None:
        fields.append(e.p("throws", throws))
    return e.call(e.fld(js, "fn"), e.rec(*fields))


def _jmod_t(e):
    return t(e, "jmod")


def _render_t(e):
    return e.rec(e.p("js", str_(e)), e.p("map", str_(e)), e.p("frames", str_(e)))


def _insts_t(e):
    return e.list_type(t(e, "jinst"))


def _insts_new(e):
    return e.list_new(lt(e, "jinst"))


def _inst(e, text, loc_):
    return mk(
        e,
        "jinst",
        e.p("text", text),
        e.p("loc", loc_),
        e.p("label", e.opt_none(str_(e))),
    )


def _label_inst(e, name, loc_):
    """The landing of the labeled block `name`: its closing `}`, whose opening is placed when its region is laid out
    (`h_resolve`)."""
    return mk(
        e,
        "jinst",
        e.p("text", e.dstr("}")),
        e.p("loc", loc_),
        e.p("label", e.opt_some(str_(e), name)),
    )


def _cell(e, name, value):
    return e.let(name, e.rec(e.p("v", value)))


def _cv(e, name):
    return e.fld(e.v(name), "v")


def _unit_t(e, obj):
    return mk_arg(e, obj, e.tup())


def _bool_t(e):
    return _unit_t(e, "jt_bool")


def _string_t(e):
    return _unit_t(e, "jt_string")


def _jval(e, ty_, expr, temp=False, place=False):
    """A js value: its type and the expression reading it. `temp`: the expression is a fresh `var` of its own (a
    binding reuses it); `place`: the expression can be assigned to (a variable, field or element).
    """
    temp_ = e.b(temp) if isinstance(temp, bool) else temp
    place_ = e.b(place) if isinstance(place, bool) else place
    return mk(
        e,
        "jval",
        e.p("ty", ty_),
        e.p("expr", expr),
        e.p("temp", temp_),
        e.p("place", place_),
    )


def _bind_impl(e, x, obj):
    """`let` of an `obj` value: a value already in a fresh `var` of its own is the binding; anything else is copied
    into one."""
    bind_fresh_impl(
        e,
        x,
        obj,
        lambda br_t: unwrap_m(e, cast_value(e, xx(e), loc(e), outer(e), a(e, "cv")), br_t),
        _insts_new,
        _append_code,
        _code_of,
        lambda v: _jv(e, v),
        lambda br_t: _fresh(e, _xmod_ret(e, br_t)),
        lambda r, v, vo: _inst(e, _cat(e, "var ", r, " = ", e.call_m(vo, "expr", e.tup()), ";"), loc(e)),
        lambda r: mk(e, "jbinding", e.p("name", r), e.p("ty", outer(e))),
    )


def _jv(e, cve_tp):
    return reinterpret(e, cve_value(e, cve_tp), "jval")


def _jv_expr(e, cve_tp):
    return e.call_m(_jv(e, cve_tp), "expr", e.tup())


def _append_code(e, out, code_tp):
    return hf_rec(e, "h_append", e.p("out", out), e.p("code", code_tp))


def _code_of(e, insts):
    return hf(e, "h_code", insts)


def _fresh(e, mod):
    return e.call_m(mod, "fresh", e.tup())


def _xmod(e):
    return _xmod_ret(e, e.mb.types_cve())


def _xmod_ret(e, ret_inner):
    return e.call_m(
        unwrap_m(
            e,
            e.call(
                e.mb.reinterpret(),
                e.tup(loc(e), e.fld(xx(e), "target"), lt(e, "jtarget")),
            ),
            ret_inner,
        ),
        "mod",
        e.tup(),
    )


def _to(e, ty_, cv):
    """`cv` converted to the js type `ty_` (the type's own casts: literals, lossless widenings, loads); in a body
    returning `eresult(cve)`, a failed conversion returns its errors."""
    return unwrap_cve_m(e, cast_value(e, xx(e), loc(e), ty_, cv))


def _recv_res(e):
    """A field's receiver (`value`) converted to its type (`outer`), the result bound as `v__r`: the field's other
    checks run besides it (`_ret_v`, `_key_miss`)."""
    return e.let("v__r", cast_value(e, xx(e), loc(e), outer(e), a(e, "value")))


def _ret_v(e, value):
    """Returns `value` from a field (a method body), `v` bound to the converted receiver (`_recv_res`), whose errors
    return instead."""
    return e.seq(e.let("v", unwrap_cve_m(e, e.v("v__r"))), ret_m(e, value))


def _key_miss(e, msg):
    """Returns the error `msg` (the field's key names no member) from a field, together with the errors of its
    receiver's conversion (`_recv_res`)."""
    gather = tm.fail_collect(e, "__kc", e.seq())
    return e.seq(
        tm.gather_let(e, "__kc"),
        e.match_er(e.v("v__r"), "__kr", e.seq(), gather.errs(e.v("__kr"))),
        gather(msg),
        ret_m(e, e.eresult_errs(cve_t(e), e.v("__kc"))),
    )


def _is_js(e, xx_, cv):
    return hf_rec(e, "h_is_js", e.p("xx", xx_), e.p("cv", cv))


def _tag(e, xx_, typ):
    """The js runtime tag of a js type (`typeof`'s answer, or `null`/`undefined`): what a union tells members by."""
    return acc(e, xx_, typ, "jtype_m", "tag")


def _value_ty(e, xx_, typ):
    """The js type holding the values of `typ` as js values: a declaration's type (`jglobal`, `jfdep`, `jddep`: its
    values are empties) is the type it names; any other type is itself."""
    return e.if_else(
        has(e, xx_, typ, "jglobal_m"),
        acc(e, xx_, typ, "jglobal_m", "ty"),
        e.if_else(
            has(e, xx_, typ, "jfdep_m"),
            acc(e, xx_, typ, "jfdep_m", "ty"),
            e.if_else(has(e, xx_, typ, "jddep_m"), acc(e, xx_, typ, "jddep_m", "ty"), typ),
        ),
    )


def _arm_stmts(e, cv_var, fail):
    """Appends an arm's statements to `bo`, assigning its value (if any) to the result variable, converted to the
    first valued arm's type (`rt`, the type it names for a declaration: `_value_ty`), and tracks in `st` whether arms
    have values and whether any falls through; the arm's errors leave by `fail` (a `Fail`: the arm's part).
    """
    valued = cve_has(e, e.v(cv_var))
    return e.seq(
        e.if_only(e.not_(valued), _append_code(e, e.v("bo"), cve_code(e, e.v(cv_var)))),
        e.if_only(
            valued,
            e.seq(
                tm.arms_first_valued(
                    e,
                    _value_ty(e, xx(e), cve_type(e, e.v(cv_var))),
                    e.if_only(
                        e.not_(_is_js(e, xx(e), e.v(cv_var))),
                        fail("the first valued branch must yield a js value"),
                    ),
                ),
                e.let(
                    "bv",
                    tm.unwrap_or(e, cast_value(e, xx(e), loc(e), e.fld(e.v("st"), "ty", "value"), e.v(cv_var)), fail),
                ),
                _append_code(e, e.v("bo"), cve_code(e, e.v("bv"))),
                push(
                    e,
                    e.v("bo"),
                    _inst(
                        e,
                        e.cat(
                            e.fld(e.v("st"), "res"),
                            e.s(" = "),
                            _jv_expr(e, e.v("bv")),
                            e.s(";"),
                        ),
                        loc(e),
                    ),
                ),
            ),
        ),
        e.if_only(
            and_b(e, e.not_(valued), e.not_(cve_ended(e, e.v(cv_var)))),
            e.mb.set(e.fld(e.v("st"), "novalue"), tm.dtrue(e)),
        ),
        e.if_only(
            e.not_(cve_ended(e, e.v(cv_var))),
            e.mb.set(e.fld(e.v("st"), "ended"), tm.dfalse(e)),
        ),
    )


def _resolved(e, insts, out, make):
    """Lays out the statements `insts` (`h_resolve`) and appends `make(text, loc)` of each to `out`."""
    return e.foreach(
        hf(e, "h_resolve", insts),
        "i0",
        push(
            e,
            out,
            make(
                e.call_m(e.v("i0"), "text", e.tup()),
                e.call_m(e.v("i0"), "loc", e.tup()),
            ),
        ),
    )


def _push_indented(e, insts, pre, extra):
    """Lays out a region's statements and appends them to `out` indented."""
    return _resolved(
        e,
        insts,
        e.v("out"),
        lambda text, loc_: _inst(e, e.cat(pre, e.s(extra), text), loc_),
    )


def _arms_layout(e, *pre):
    """A structured `if`/`match` over `arms` (a list of `{condition, body}`, each condition a `bool`) and `els` (the
    optional else body), after the statements `pre` (which also append to `out`, e.g. a match's base code): each later
    condition nests in the previous `else` (its statements run only there); a valued result is a variable assigned in
    every arm, typed by the first valued arm. Every condition and every arm runs before any failure leaves: their
    errors leave together (an arm whose first value fails types no result, so a later arm is the first valued one)."""
    return body(
        e,
        e.let("mod", _xmod(e)),
        e.let("out", _insts_new(e)),
        *pre,
        tm.arms_state(e, e.p("res", _fresh(e, e.v("mod")))),
        count_let(e, "nc"),
        count_loop(e, "nc", e.v("arms")),
        e.let("ci", e.rec(e.p("v", e.int_of(0)))),
        tm.gather_let(e, "__arc"),
        e.foreach(
            e.v("arms"),
            "br",
            e.seq(
                e.let("pre", indent_of(e, e.v("arms"), e.fld(e.v("ci"), "v"))),
                e.mb.labeled(
                    "__acl",
                    e.seq(
                        e.let(
                            "c",
                            tm.unwrap_or(
                                e,
                                cast_value(e, xx(e), loc(e), _bool_t(e), e.fld(e.v("br"), "condition")),
                                tm.fail_collect(e, "__arc", e.mb.return_label("__acl")),
                            ),
                        ),
                        e.let("cl", _insts_new(e)),
                        _append_code(e, e.v("cl"), cve_code(e, e.v("c"))),
                        _push_indented(e, e.v("cl"), e.v("pre"), ""),
                        push(
                            e,
                            e.v("out"),
                            _inst(
                                e,
                                e.cat(e.v("pre"), e.s("if ("), _jv_expr(e, e.v("c")), e.s(") {")),
                                loc(e),
                            ),
                        ),
                    ),
                ),
                e.mb.labeled(
                    "__abl",
                    e.seq(
                        e.let("bo", _insts_new(e)),
                        e.let("b", e.fld(e.v("br"), "body")),
                        _arm_stmts(e, "b", tm.fail_collect(e, "__arc", e.mb.return_label("__abl"))),
                        _push_indented(e, e.v("bo"), e.v("pre"), "  "),
                    ),
                ),
                e.incr(e.fld(e.v("ci"), "v")),
                e.if_else(
                    or_b(
                        e,
                        e.mb.operator_lt(e.fld(e.v("ci"), "v"), e.fld(e.v("nc"), "v")),
                        e.fld(e.v("els"), "is_some"),
                    ),
                    push(
                        e,
                        e.v("out"),
                        _inst(e, e.cat(e.v("pre"), e.s("} else {")), loc(e)),
                    ),
                    push(e, e.v("out"), _inst(e, e.cat(e.v("pre"), e.s("}")), loc(e))),
                ),
            ),
        ),
        e.if_only(
            e.fld(e.v("els"), "is_some"),
            e.seq(
                e.let("pre", indent_of(e, e.v("arms"), e.fld(e.v("nc"), "v"))),
                e.mb.labeled(
                    "__ael",
                    e.seq(
                        e.let("bo", _insts_new(e)),
                        e.let("b", e.fld(e.v("els"), "value")),
                        _arm_stmts(e, "b", tm.fail_collect(e, "__arc", e.mb.return_label("__ael"))),
                        _push_indented(e, e.v("bo"), e.v("pre"), ""),
                    ),
                ),
                # With no arms (a one-case match), the else body stands alone.
                e.if_only(
                    e.mb.operator_gt(e.fld(e.v("nc"), "v"), num(e, 0)),
                    push(
                        e,
                        e.v("out"),
                        _inst(
                            e,
                            e.cat(
                                indent_of(
                                    e,
                                    e.v("arms"),
                                    e.mb.operator_sub(e.fld(e.v("nc"), "v"), num(e, 1)),
                                ),
                                e.s("}"),
                            ),
                            loc(e),
                        ),
                    ),
                ),
            ),
        ),
        tm.fail_gathered(e, "__arc", tm.fail_ret(e)),
        e.if_only(e.not_(e.fld(e.v("els"), "is_some")), tm.arms_no_else(e)),
        e.let(
            "depth",
            e.rec(e.p("v", e.mb.operator_sub(e.fld(e.v("nc"), "v"), num(e, 2)))),
        ),
        e.foreach(
            e.v("arms"),
            "_",
            e.if_only(
                e.mb.operator_ge(e.fld(e.v("depth"), "v"), num(e, 0)),
                e.seq(
                    push(
                        e,
                        e.v("out"),
                        _inst(
                            e,
                            e.cat(
                                indent_of(e, e.v("arms"), e.fld(e.v("depth"), "v")),
                                e.s("}"),
                            ),
                            loc(e),
                        ),
                    ),
                    e.mb.set(
                        e.fld(e.v("depth"), "v"),
                        e.mb.operator_sub(e.fld(e.v("depth"), "v"), num(e, 1)),
                    ),
                ),
            ),
        ),
        *tm.arms_finish(e, _code_of(e, e.v("out")), "if"),
        e.let("all", _insts_new(e)),
        push(
            e,
            e.v("all"),
            _inst(e, e.cat(e.s("var "), e.fld(e.v("st"), "res"), e.s(";")), loc(e)),
        ),
        e.foreach(e.v("out"), "i0", push(e, e.v("all"), e.v("i0"))),
        e.ret(
            ok_cve(
                e,
                cv_of(
                    e,
                    _code_of(e, e.v("all")),
                    _jval(e, e.fld(e.v("st"), "ty", "value"), e.fld(e.v("st"), "res")),
                ),
            )
        ),
    )


def _if_hook(e):
    """A structured `if` (`_arms_layout`) over the target's conditions."""
    return _arms_layout(
        e,
        e.let("arms", e.list_new(e.rec(e.p("condition", cve_t(e)), e.p("body", cve_t(e))))),
        e.foreach(
            a(e, "conditions"),
            "cb",
            push(
                e,
                e.v("arms"),
                e.rec(
                    e.p("condition", e.fld(e.v("cb"), "condition")),
                    e.p("body", e.fld(e.v("cb"), "body")),
                ),
            ),
        ),
        e.let("els", a(e, "else")),
    )


def _const_str(e, cv):
    return hf_rec(e, "h_const_str", e.p("xx", xx(e)), e.p("cv", cv))


def _param_t(e):
    return e.rec(e.p("name", str_(e)), e.p("ty", ty(e)))


def _params_t(e):
    return e.list_type(_param_t(e))


def _args_t(e):
    return e.rec(e.p("code", code_t(e)), e.p("exprs", e.list_type(str_(e))))


def _args_of(e, params):
    """The call's arguments converted to the parameter types `params` (the argument itself for one parameter,
    otherwise a tuple of one element per parameter), as an eresult of `_args_t`."""
    return hf_rec(
        e,
        "h_args",
        e.p("xx", xx(e)),
        e.p("loc", loc(e)),
        e.p("cv", a(e, "argument")),
        e.p("params", params),
    )


def _jgfn_staged(e, staged, fail=None):
    """The value of `staged` evaluated as a constant; its errors leave by `fail` (the error result by default)."""
    return tm.unwrap_or(e, const_eval_in(e, xx(e), loc(e), e.stage(staged)), fail or tm.fail_ret(e))


def _jgfn_field(e, key, fail=None):
    """The definition argument's field `key` (a name, or an expression); its errors leave by `fail` (the error
    result by default)."""
    key_ = e.s(key) if isinstance(key, str) else key
    return tm.unwrap_or(e, e.call_m(e.v("fields"), "get", key_), fail or tm.fail_ret(e))


def _part_bound(e, c, label, binds, stmts):
    """A definition's independent part: the statement binding `label + "_o"` to an option of the record of the
    values `stmts(fail)` (statements leaving by `fail`) bind to the names of `binds` (`(name, type)` pairs), none
    when the part failed, its errors added to the expr_err list `c` (`fail_gathered`, then `_part_read`)."""
    rt = e.rec(*[e.p(n, t_) for n, t_ in binds])
    fail = tm.fail_collect(e, c, e.mb.return_to(label, e.opt_none(rt)))
    return e.let(
        label + "_o",
        e.mb.labeled(
            label,
            e.seq(*stmts(fail), e.mb.return_to(label, e.opt_some(rt, e.rec(*[e.p(n, e.v(n)) for n, _ in binds])))),
        ),
    )


def _part_read(e, label, binds):
    """Statements binding the names of `binds` to the values of the part `label` (`_part_bound`), once every part's
    errors have left."""
    return [e.let(n, e.fld(e.v(label + "_o"), "value", n)) for n, _ in binds]


def _part_plain(e, c, label, stmts):
    """A definition's independent part binding nothing: the statements `stmts(fail)`, leaving by `fail`, their
    errors added to the expr_err list `c`."""
    return e.mb.labeled(label, e.seq(*stmts(tm.fail_collect(e, c, e.mb.return_label(label)))))


def _push_utf8(e, out, text):
    return e.foreach(e.call(e.mb.eval_str_utf8(), text), "__b", push(e, out, e.v("__b")))


def _lines(e, insts, out, indent):
    """Lays out a function's or the module's statements (`h_resolve`), adding each as a line (its text and location)
    to `out` (a `jtext`)."""
    return e.foreach(
        hf(e, "h_resolve", insts),
        "i0",
        _add(
            e,
            out,
            e.cat(e.s(indent), e.call_m(e.v("i0"), "text", e.tup())),
            e.opt_some(loc_t(e), e.call_m(e.v("i0"), "loc", e.tup())),
        ),
    )


def _text_new(e):
    """An empty `jtext`."""
    return mk(e, "jtext", e.p("lines", e.list_new(str_(e))), e.p("locs", e.list_new(_loc_opt_t(e))))


def _loc_opt_t(e):
    return e.call(e.mb.types_option(), loc_t(e))


def _add(e, text_obj, text, loc_):
    """The line `text` onto the `jtext` `text_obj`, mapping to the source location `loc_` (an option; none for text
    with no source location); the frame is resolved when the application renders."""
    return e.call_m(text_obj, "add", e.rec(e.p("text", text), e.p("loc", loc_)))


def _add_plain(e, text_obj, text):
    return _add(e, text_obj, text, e.opt_none(loc_t(e)))


def _sym_of(e, hint, id_):
    """The js symbol of the identity `id_`: `tm.sym_of` with `$` separators (a valid js identifier)."""
    return tm.sym_of(e, hint, id_, "$")


def _mod_new_stmts(e, id_expr):
    """Statements binding `m` to a fresh builder of identity `id_expr` with its own context (a scope and an eval
    context of its own; module code and function bodies compile against it)."""
    return [
        e.let(
            "m",
            mk(
                e,
                "jmod",
                e.p("id", id_expr),
                e.p("n", num(e, 0)),
                e.p("xx", e.opt_none(e.types_expr_context())),
                e.p("funcs", e.list_new(lt(e, "jfunc"))),
                e.p("stmts", _text_new(e)),
                e.p("exports", e.list_new(str_(e))),
                e.p("frames", e.call(e.lower(e.fld(e.v("srcmap"), "new")), e.tup())),
                e.p("labels", e.list_new(lt(e, "jlabel"))),
                e.p("uses", e.list_new(lt(e, "jdepuse"))),
            ),
        ),
        e.let("tgt", mk(e, "jtarget", e.p("mod", e.v("m")))),
        e.let("vx", e.call(e.eval_builtin("eval_context"), e.tup())),
        e.let(
            "sc",
            e.call(
                e.eval_builtin("scope"),
                e.rec(e.p("vx", e.v("vx")), e.p("entries", e.map_new(e.mb.types_constkey(), e.mb.eval_binding()))),
            ),
        ),
        e.let(
            "ctx",
            e.call(
                e.eval_builtin("expr_context"),
                e.rec(
                    e.p("scope", e.v("sc")),
                    e.p("target", e.mb.as_(e.v("tgt"), e.mb.eval_target())),
                    e.p("vx", e.v("vx")),
                    e.p("exception_type", e.mb.opt_none_type()),
                ),
            ),
        ),
        e.call_m(e.v("m"), "set_xx", e.v("ctx")),
    ]


# how js compiles a function dependency (`tm.dep_compile`): a unit is a `jfunc`, the symbol a js identifier
_DEP = tm.DepCompile("jfunc", "$", lambda e, f: _mod_new_stmts(e, f("id")), lambda e, field: ())


# Each js type's own identity marker: a type that stands in for another (a global) answers every aspect of
# the type it holds except these, so it never passes for that type.
JT_IDENT = [
    "jnumber_m",
    "jbigint_m",
    "jbool_m",
    "jstring_m",
    "jnull_m",
    "jundef_m",
    "jvoid_m",
    "jany_m",
    "jfn_m",
    "jctor_m",
    "jglobal_m",
    "jfdep_m",
    "jddep_m",
    "jarray_m",
    "jcursor_m",
    "jrec_m",
    "jmethod_m",
    "jobj_m",
    "junion_m",
    "jtagged_m",
    "jimpl_m",
]

CMP_OPS = {"eq": "===", "ne": "!==", "lt": "<", "le": "<=", "gt": ">", "ge": ">="}
NUM_BIN = {
    "add": "+",
    "sub": "-",
    "mul": "*",
    "div": "/",
    "mod": "%",
    "and": "&",
    "or": "|",
    "xor": "^",
    "shl": "<<",
    "shr": ">>",
    "ushr": ">>>",
}


def _cat(e, *parts):
    return e.cat(*[e.s(p_) if isinstance(p_, str) else p_ for p_ in parts])


def _op_impl(e, x, obj, op_, rty, expr_of, unary=False):
    """`op_` on `obj` values: both operands converted to this type (`outer`), the result a pure expression of type
    `rty`; `expr_of(a, b)` gives the expression (an expr) from the operands' expressions.
    """
    items = [("o1", cast_value(e, xx(e), loc(e), outer(e), a(e, "base")))]
    if not unary:
        items.append(("o2", cast_value(e, xx(e), loc(e), outer(e), a(e, "reference"))))
    stmts = deferred_m(e, cve_t(e), *items)
    stmts.append(e.let("out", _insts_new(e)))
    stmts.append(_append_code(e, e.v("out"), cve_code(e, e.v("o1"))))
    if not unary:
        stmts.append(_append_code(e, e.v("out"), cve_code(e, e.v("o2"))))
    a_ = _jv_expr(e, e.v("o1"))
    b_ = None if unary else _jv_expr(e, e.v("o2"))
    stmts.append(e.ret(ok_cve(e, cv_of(e, _code_of(e, e.v("out")), _jval(e, rty, expr_of(a_, b_))))))
    x.append(e.impl_interface(e.v(obj), op_iface(e, op_), e.p(op_, body(e, *stmts))))


def _short_impl(e, x, op_, test):
    """Short-circuiting `op_` (`and`/`or`) on bools: the left operand lands in a fresh `var`, and the right
    operand's statements run, assigning it, only when `test` (`r` or `!r`) holds."""
    x.append(
        e.impl_interface(
            e.v("jt_bool"),
            op_iface(e, op_),
            e.p(
                op_,
                body(
                    e,
                    *deferred_m(
                        e,
                        cve_t(e),
                        ("o1", cast_value(e, xx(e), loc(e), outer(e), a(e, "base"))),
                        ("o2", cast_value(e, xx(e), loc(e), outer(e), a(e, "reference"))),
                    ),
                    e.let("r", _fresh(e, _xmod(e))),
                    e.let("out", _insts_new(e)),
                    _append_code(e, e.v("out"), cve_code(e, e.v("o1"))),
                    push(
                        e,
                        e.v("out"),
                        _inst(
                            e,
                            _cat(e, "var ", e.v("r"), " = ", _jv_expr(e, e.v("o1")), ";"),
                            loc(e),
                        ),
                    ),
                    push(
                        e,
                        e.v("out"),
                        _inst(e, _cat(e, "if (", test(e.v("r")), ") {"), loc(e)),
                    ),
                    e.let("ro", _insts_new(e)),
                    _append_code(e, e.v("ro"), cve_code(e, e.v("o2"))),
                    push(
                        e,
                        e.v("ro"),
                        _inst(
                            e,
                            _cat(e, e.v("r"), " = ", _jv_expr(e, e.v("o2")), ";"),
                            loc(e),
                        ),
                    ),
                    _push_indented(e, e.v("ro"), e.dstr(""), "  "),
                    push(e, e.v("out"), _inst(e, e.dstr("}"), loc(e))),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                _code_of(e, e.v("out")),
                                _jval(e, outer(e), e.v("r"), True),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


# The js types whose values sit in their slot (a variable, a field, an element) by value: a reference to such a place
# is the value itself, so a mutable reference to it cannot be kept (`_reference_impl`). Every other js type's values
# are object references (an array, an object, a method, a union or tagged value): a reference to the place is the
# object. `any` may hold a primitive, so it is a slot type.
_SLOT_TYPES = frozenset(["jt_number", "jt_bigint", "jt_bool", "jt_string", "jt_any"])


def _reference_impl(e, x, obj, slot):
    """The compiler's reference aspect for the type `obj` (target_mb.reference_value_impl, js's value model): a place
    is a `jval` that can be assigned to (a variable, field or element); a kept reference is the same expression no
    longer marked a place. `slot`: a mutable reference to an `obj` place cannot be kept (`_SLOT_TYPES`)."""

    def kept():
        return ok_cve(
            e,
            cv_of(
                e,
                cve_code(e, a(e, "cv")),
                _jval(e, outer(e), _jv_expr(e, a(e, "cv")), e.call_m(_jv(e, a(e, "cv")), "temp", e.tup()), False),
            ),
        )

    tm.reference_value_impl(
        e,
        x,
        obj,
        slot,
        "js",
        lambda cv: e.call_m(_jv(e, cv), "place", e.tup()),
        kept,
        "variable, field or element",
    )


def _set_impl(e, x, obj):
    """Assignment to an `obj` place (a variable, field or element): `target = value;`, the value converted to the
    place's type."""
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_set(),
            e.p(
                "set",
                body(
                    e,
                    # the place (converted, then checked assignable) and the value are independent: both run first
                    *deferred_m(
                        e,
                        cve_t(e),
                        (
                            "t",
                            tm.as_er(
                                e,
                                e.mb.labeled(
                                    "__tpl",
                                    e.seq(
                                        e.let(
                                            "__t0",
                                            tm.must_ok(e, cast_value(e, xx(e), loc(e), outer(e), a(e, "target"))),
                                        ),
                                        e.if_only(
                                            e.not_(e.call_m(_jv(e, e.v("__t0")), "place", e.tup())),
                                            tm.fail_err(
                                                e, loc(e), "js: this value is not a variable, field or element"
                                            ),
                                        ),
                                        e.mb.return_to("__tpl", e.v("__t0")),
                                    ),
                                ),
                                cve_t(e),
                            ),
                        ),
                        ("v", cast_value(e, xx(e), loc(e), outer(e), a(e, "value"))),
                    ),
                    e.let("out", _insts_new(e)),
                    _append_code(e, e.v("out"), cve_code(e, e.v("t"))),
                    _append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                    push(
                        e,
                        e.v("out"),
                        _inst(
                            e,
                            _cat(
                                e,
                                _jv_expr(e, e.v("t")),
                                " = ",
                                _jv_expr(e, e.v("v")),
                                ";",
                            ),
                            loc(e),
                        ),
                    ),
                    e.ret(ok_cve(e, cv_no(e, _code_of(e, e.v("out"))))),
                ),
            ),
        )
    )


def _js_type(
    e,
    x,
    obj,
    desc,
    marker,
    aspect_ids,
    can_cast_from,
    cast_from,
    is_equal_,
    tag,
    marker_fields=(),
    exporter=None,
    cast_to=None,
):
    """A js value type: `desc`, its own identity `marker` (implemented with `marker_fields`, pairs of a marker method
    and its value), `jtype_m` (its runtime tag), `bind`, `set` and the reference aspect (its storage class from
    `_SLOT_TYPES`), plus `aspect_ids` (implemented by the caller);
    `cast_to`: its (`can_cast_to`, `cast_to`) bodies, when its values convert to other types.
    """
    self_type(
        e,
        x,
        obj,
        desc,
        e.aspect_dispatch(
            lv(e, "jtype_m_id"),
            lv(e, marker + "_id"),
            asp_id(e, "bind"),
            asp_id(e, "set"),
            asp_id(e, "reference"),
            *aspect_ids,
        ),
        can_cast_from,
        cast_from,
        *(cast_to or (no_cast_to(e), cast_to_panic(e))),
        is_equal_,
        exporter,
    )
    x.append(e.impl_interface(e.v(obj), t(e, marker), *[e.p(k, v) for k, v in marker_fields]))
    x.append(e.impl_interface(e.v(obj), t(e, "jtype_m"), e.p("tag", tag), e.p("base", outer(e))))
    _bind_impl(e, x, obj)
    _set_impl(e, x, obj)
    _reference_impl(e, x, obj, obj in _SLOT_TYPES)


def _stand_in_dispatch(e, own_marker, held):
    """The aspects of a type standing in for the type `held` (a global): its own marker, none of the js
    types' identity markers, and every other aspect of `held`."""
    ident = e.eq(a(e, "key"), lv(e, JT_IDENT[0] + "_id"))
    for m in JT_IDENT[1:]:
        ident = or_b(e, ident, e.eq(a(e, "key"), lv(e, m + "_id")))
    return e.mb.if_of(
        [
            (
                e.eq(a(e, "key"), lv(e, own_marker + "_id")),
                e.opt_some(e.mb.types_aspect(), outer(e)),
            ),
            (ident, e.opt_none(e.mb.types_aspect())),
        ],
        type_aspect(e, xx(e), held, a(e, "key")),
    )


def _const_double(e, cv):
    return e.call(
        e.eval_builtin("const_numeric_to_double"),
        e.rec(e.p("xx", xx(e)), e.p("value", cve_value(e, cv))),
    )


def _num_literal(e, bigint):
    """A constant number cast to `number` (its value as a literal) or `bigint` (an integral value, `5n`)."""
    lit = e.if_else(
        e.eq(e.call_m(e.v("l"), "to_float", e.types_double()), e.v("d")),
        to_str(e, e.v("l")),
        to_str(e, e.v("d")),
    )
    checks = []
    if bigint:
        # an integer constant's own text (exact: a double holds integers only to 2^53); any other an integral double
        checks.append(
            e.let(
                "exact",
                e.mb.as_(
                    e.call(
                        e.eval_builtin("str_to_long"),
                        e.call(
                            e.eval_builtin("const_numeric_to_str"),
                            e.rec(e.p("xx", xx(e)), e.p("value", cve_value(e, a(e, "cv")))),
                        ),
                    ),
                    e.call(e.mb.types_option(), e.mb.types_long()),
                ),
            )
        )
        checks.append(
            e.if_only(
                and_b(
                    e,
                    e.not_(e.fld(e.v("exact"), "is_some")),
                    e.not_(e.eq(e.call_m(e.v("l"), "to_float", e.types_double()), e.v("d"))),
                ),
                ret_m(
                    e,
                    err_cve(
                        e,
                        loc(e),
                        "js: a bigint literal must be an integer in the 64-bit range",
                    ),
                ),
            )
        )
        lit = _cat(
            e,
            e.match_of(e.v("exact"), "__x", None, e.p("some", to_str(e, e.v("__x"))), e.p("none", to_str(e, e.v("l")))),
            "n",
        )
    return e.seq(
        e.let("d", _const_double(e, a(e, "cv"))),
        e.let("l", e.call_m(e.v("d"), "trunc", e.mb.types_long())),
        *checks,
        ret_m(e, ok_cve(e, cv_of(e, cve_code(e, a(e, "cv")), _jval(e, outer(e), lit)))),
    )


def _num_types(e, x):
    """`number` (a js number) and `bigint` (a js BigInt), with js's operators on each (`>>>` is number-only, as in
    js). A constant converts to either (`bigint` takes integers); the lossy conversions are methods
    (`_conv_methods`): `b.wrap(bigint)`, `x.to_float(number)`, `n.trunc(bigint)`."""
    _conv_methods(e, x)
    for obj, desc, marker, convs, bigint in [
        ("jt_number", "number", "jnumber_m", ["to_float", "trunc"], False),
        ("jt_bigint", "bigint", "jbigint_m", ["wrap", "to_float"], True),
    ]:
        bins = [o for o in NUM_BIN if not (bigint and o == "ushr")]
        _js_type(
            e,
            x,
            obj,
            e.s(desc),
            marker,
            [asp_id(e, "field")] + [op_id(e, o) for o in bins + list(CMP_OPS) + ["neg", "bit_not"]],
            body(
                e,
                e.ret(
                    or_b(
                        e,
                        is_equal(e, xx(e), outer(e), src_type(e)),
                        is_const(e, xx(e), src_type(e)),
                    )
                ),
            ),
            body(
                e,
                e.if_only(
                    is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))),
                    ret_m(e, ok_cve(e, a(e, "cv"))),
                ),
                _num_literal(e, bigint),
            ),
            body(e, e.ret(has(e, xx(e), a(e, "other"), marker))),
            e.dstr(desc),
        )
        for o in bins:
            _op_impl(
                e,
                x,
                obj,
                o,
                outer(e),
                lambda a_, b_, o=o: _cat(e, "(", a_, " " + NUM_BIN[o] + " ", b_, ")"),
            )
        _op_impl(
            e,
            x,
            obj,
            "neg",
            outer(e),
            lambda a_, b_: _cat(e, "(- ", a_, ")"),
            unary=True,
        )
        _op_impl(
            e,
            x,
            obj,
            "bit_not",
            outer(e),
            lambda a_, b_: _cat(e, "(~", a_, ")"),
            unary=True,
        )
        for o, js_op in CMP_OPS.items():
            _op_impl(
                e,
                x,
                obj,
                o,
                _bool_t(e),
                lambda a_, b_, js_op=js_op: _cat(e, "(", a_, " " + js_op + " ", b_, ")"),
            )
        tm.method_fields(e, x, obj, [(m, "jconv_" + m) for m in convs])


def _conv_methods(e, x):
    """The lossy conversions as methods on number and bigint values (`as` only converts losslessly), each taking the
    js type it converts to: `wrap(bigint)` on a bigint (every bigint fits: the value itself), `to_float(number)` on
    either (`Number(b)`; a number is itself) and `trunc(bigint)` on a number (`BigInt(Math.trunc(n))`). One bound
    method type each (`jconv_wrap`, `jconv_to_float`, `jconv_trunc`)."""
    rc = e.v("rc")

    def converted(pre, post):
        return ok_cve(
            e,
            cv_of(
                e,
                cve_code(e, rc),
                _jval(e, e.v("to"), _cat(e, pre, _jv_expr(e, rc), post)),
            ),
        )

    def conversion(op_, to_marker, to_desc, *stmts):
        obj = "jconv_" + op_
        tm.method_type(e, x, obj, "js conversion " + op_)
        x.append(
            e.impl_interface(
                e.v(obj),
                asp_iface(e, "function"),
                e.p(
                    "call",
                    body(
                        e,
                        *tm.const_type_arg(e, "js conversion", a(e, "argument"), "to"),
                        e.if_only(
                            e.not_(has(e, xx(e), e.v("to"), to_marker)),
                            ret_m(
                                e,
                                err_cve(
                                    e,
                                    loc(e),
                                    e.cat(
                                        e.s("js: " + op_ + " converts to " + to_desc + ", not "),
                                        ty_desc(e, e.v("to")),
                                    ),
                                ),
                            ),
                        ),
                        e.let(
                            "rc",
                            cv_of(
                                e,
                                cve_code(e, a(e, "function")),
                                cve_value(e, tm.recv_of(e)),
                            ),
                        ),
                        *stmts,
                    ),
                ),
                e.p("exception_type", e.option_type_lowered_none()),
            )
        )

    conversion("wrap", "jbigint_m", "bigint", e.ret(ok_cve(e, rc)))
    conversion(
        "to_float",
        "jnumber_m",
        "number",
        e.if_only(has(e, xx(e), cve_type(e, rc), "jnumber_m"), ret_m(e, ok_cve(e, rc))),
        e.ret(converted("Number(", ")")),
    )
    conversion("trunc", "jbigint_m", "bigint", e.ret(converted("BigInt(Math.trunc(", "))")))


def _eq_impls(e, x, obj):
    for o in ["eq", "ne"]:
        _op_impl(
            e,
            x,
            obj,
            o,
            _bool_t(e),
            lambda a_, b_, o=o: _cat(e, "(", a_, " " + CMP_OPS[o] + " ", b_, ")"),
        )


def _scalar_types(e, x):
    """`bool` (`and`/`or` short-circuit), `string`, `null`, `undefined` and `void` (a function's absent result: no
    values)."""
    bool_ids = [op_id(e, o) for o in ["and", "or", "xor", "eq", "ne", "bit_not"]]
    _js_type(
        e,
        x,
        "jt_bool",
        e.s("bool"),
        "jbool_m",
        bool_ids,
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), src_type(e)),
                    has_b(e, xx(e), src_type(e), e.eval_builtin("aspect_bool_const")),
                )
            ),
        ),
        body(
            e,
            e.let("st", cve_type(e, a(e, "cv"))),
            e.if_only(is_equal(e, xx(e), outer(e), e.v("st")), ret_m(e, ok_cve(e, a(e, "cv")))),
            e.ret(
                ok_cve(
                    e,
                    cv_of(
                        e,
                        cve_code(e, a(e, "cv")),
                        _jval(
                            e,
                            outer(e),
                            e.if_else(
                                bim(
                                    e,
                                    e.eval_builtin("aspect_bool_const"),
                                    "get",
                                    lookup_v(
                                        e,
                                        xx(e),
                                        e.v("st"),
                                        e.eval_builtin("aspect_bool_const"),
                                    ),
                                    cve_value(e, a(e, "cv")),
                                ),
                                e.dstr("true"),
                                e.dstr("false"),
                            ),
                        ),
                    ),
                )
            ),
        ),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "jbool_m"))),
        e.dstr("boolean"),
    )
    _short_impl(e, x, "and", lambda r: r)
    _short_impl(e, x, "or", lambda r: _cat(e, "!", r))
    _op_impl(
        e,
        x,
        "jt_bool",
        "xor",
        outer(e),
        lambda a_, b_: _cat(e, "(", a_, " !== ", b_, ")"),
    )
    _eq_impls(e, x, "jt_bool")
    _op_impl(
        e,
        x,
        "jt_bool",
        "bit_not",
        outer(e),
        lambda a_, b_: _cat(e, "(!", a_, ")"),
        unary=True,
    )

    _js_type(
        e,
        x,
        "jt_string",
        e.s("string"),
        "jstring_m",
        [op_id(e, "add"), asp_id(e, "field")] + [op_id(e, o) for o in CMP_OPS],
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), src_type(e)),
                    has_b(e, xx(e), src_type(e), e.mb.eval_aspect_string_const()),
                )
            ),
        ),
        body(
            e,
            e.let("st", cve_type(e, a(e, "cv"))),
            e.if_only(is_equal(e, xx(e), outer(e), e.v("st")), ret_m(e, ok_cve(e, a(e, "cv")))),
            e.ret(
                ok_cve(
                    e,
                    cv_of(
                        e,
                        cve_code(e, a(e, "cv")),
                        _jval(e, outer(e), hf(e, "h_str_lit", _const_str(e, a(e, "cv")))),
                    ),
                )
            ),
        ),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "jstring_m"))),
        e.dstr("string"),
    )
    _op_impl(
        e,
        x,
        "jt_string",
        "add",
        outer(e),
        lambda a_, b_: _cat(e, "(", a_, " + ", b_, ")"),
    )
    for o, js_op in CMP_OPS.items():
        _op_impl(
            e,
            x,
            "jt_string",
            o,
            _bool_t(e),
            lambda a_, b_, js_op=js_op: _cat(e, "(", a_, " " + js_op + " ", b_, ")"),
        )
    x.append(
        e.impl_interface(
            e.v("jt_string"),
            asp_iface(e, "field"),
            e.p(
                "field",
                body(
                    e,
                    _recv_res(e),
                    e.if_only(
                        e.not_(tm.key_eq(e, a(e, "key"), "length")),
                        _key_miss(e, "js: a string's only field is length"),
                    ),
                    e.let("v", unwrap_cve_m(e, e.v("v__r"))),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                cve_code(e, e.v("v")),
                                _jval(
                                    e,
                                    _unit_t(e, "jt_number"),
                                    _cat(e, _jv_expr(e, e.v("v")), ".length"),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )

    # `null` and `undefined`: their one value is the literal, written `() as js.null`.
    for obj, marker, lit in [
        ("jt_null", "jnull_m", "null"),
        ("jt_undefined", "jundef_m", "undefined"),
    ]:
        empty = body(
            e,
            e.if_only(
                e.not_(e.fld(tm.tuple_types(e, xx(e), src_type(e)), "is_some")),
                ret_m(e, dfalse(e)),
            ),
            count_let(e, "ne"),
            count_loop(
                e,
                "ne",
                e.fld(tm.tuple_types(e, xx(e), src_type(e)), "value"),
            ),
            e.ret(e.eq(e.fld(e.v("ne"), "v"), num(e, 0))),
        )
        _js_type(
            e,
            x,
            obj,
            e.s(lit),
            marker,
            [op_id(e, "eq"), op_id(e, "ne")],
            body(e, e.ret(or_b(e, is_equal(e, xx(e), outer(e), src_type(e)), empty))),
            body(
                e,
                e.if_only(
                    is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))),
                    ret_m(e, ok_cve(e, a(e, "cv"))),
                ),
                e.ret(
                    ok_cve(
                        e,
                        cv_of(e, cve_code(e, a(e, "cv")), _jval(e, outer(e), e.dstr(lit))),
                    )
                ),
            ),
            body(e, e.ret(has(e, xx(e), a(e, "other"), marker))),
            e.dstr(lit),
        )
        _eq_impls(e, x, obj)

    self_type(
        e,
        x,
        "jt_void",
        e.s("void"),
        e.aspect_dispatch(lv(e, "jvoid_m_id")),
        e.mb.as_(e.b(False), bool_t(e)),
        cast_to_panic(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "jvoid_m"))),
    )
    x.append(e.impl_interface(e.v("jt_void"), t(e, "jvoid_m")))


def _any_type(e, x):
    """`any`: a value of any js type (the handle table's element): every js value converts into it (`as`, a retag
    of the value's expression), `===`/`!==` compare identities, and `any_cast{value, to}` (a named conversion, as
    the wasm pointer casts: `as` never does it) views it as any js type, unchecked."""

    def retag(cv, to):
        return ok_cve(e, cv_of(e, cve_code(e, cv), _jval(e, to, _jv_expr(e, cv))))

    _js_type(
        e,
        x,
        "jt_any",
        e.s("any"),
        "jany_m",
        [op_id(e, "eq"), op_id(e, "ne")],
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), src_type(e)),
                    has(e, xx(e), src_type(e), "jtype_m"),
                )
            ),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.ret(retag(a(e, "cv"), outer(e))),
        ),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "jany_m"))),
        e.dstr("any"),
    )
    _eq_impls(e, x, "jt_any")
    tm.named_conv(
        e,
        x,
        "any_cast_b",
        "js.any_cast",
        lambda st: has(e, xx(e), st, "jany_m"),
        lambda to: has(e, xx(e), to, "jtype_m"),
        retag,
    )


def _h_callable(e, y, hname, obj):
    """`h_fn`/`h_ctor{params, ret, throws}`: a function (constructor) type over host values."""
    tm.fn_def(
        e,
        y,
        "js",
        hname,
        e.rec(
            e.p("params", e.list_type(ty(e))),
            e.p("ret", ty(e)),
            e.p("throws", e.call(e.mb.types_option(), ty(e))),
        ),
        ty(e),
    )
    tm.fn_impl(
        e,
        y,
        hname,
        body(
            e,
            e.ret(
                e.mb.as_(
                    e.call(
                        e.fld(e.lower_v("k"), obj + "_new"),
                        e.rec(
                            e.p("params", a(e, "params")),
                            e.p("ret", a(e, "ret")),
                            e.p("throws", a(e, "throws")),
                        ),
                    ),
                    ty(e),
                )
            ),
        ),
    )


def _canonical(e, entries, *, kv=False):
    """Host statements binding `keys` (canonical order) and `elems` (their types) over the host list `entries` of
    `{key, ty}`; `kv`: bind `vs`, the `{key, ty}` list in that order, instead of `elems`."""
    out = [
        e.let("__ks", e.list_new(e.mb.types_constkey())),
        e.let("__by", e.map_new(e.mb.types_constkey(), ty(e))),
        e.foreach(
            entries,
            "__en",
            e.seq(
                push(e, e.v("__ks"), e.fld(e.v("__en"), "key")),
                e.call_m(e.v("__by"), "put", e.tup(e.fld(e.v("__en"), "key"), e.fld(e.v("__en"), "ty"))),
            ),
        ),
        e.let("keys", e.call(e.eval_builtin("constkeys_canonical"), e.v("__ks"))),
    ]
    if kv:
        out += [
            e.let("vs", e.list_new(_variant_t(e))),
            e.foreach(
                e.v("keys"),
                "__k",
                push(e, e.v("vs"), e.rec(e.p("key", e.v("__k")), e.p("ty", e.call_m(e.v("__by"), "get", e.v("__k"))))),
            ),
        ]
    else:
        out += [
            e.let("elems", e.list_new(ty(e))),
            e.foreach(e.v("keys"), "__k", push(e, e.v("elems"), e.call_m(e.v("__by"), "get", e.v("__k")))),
        ]
    return out


def _host_type_fns(e, x):
    """`h_object{name}`, `h_array{elem}`, `h_union{variants: [{key, ty}, ...]}` and `h_members{object, fields,
    methods}` (lists of `{name, ty}`): the type factories `object`, `array`, `union` and `members` over host values
    (a computed name, dynamic types, lists), for host code building types from a spec; `object` must be a js.object
    type (a library's misuse otherwise). Likewise `h_tagged{variants}`, `h_tagged_declare{name}`, `h_tagged_impl{ty,
    variants}`, `h_record_declare{name}` and `h_record_impl{rec, fields}` (`variants`/`fields` lists of `{key, ty}`,
    in any order: the types order them canonically, as the const factories do), and `h_variant{ty, key}`, the
    constructor's type (a callable type: its empty value is the constructor) of the variant `key` of a tagged union,
    which must have it."""
    _fn_def(e, x, "h_tagged", e.rec(e.p("variants", _variants_t(e))), ty(e))
    fn_impl(
        e,
        x,
        "h_tagged",
        body(
            e,
            *_canonical(e, a(e, "variants"), kv=True),
            e.ret(e.mb.as_(_tagged_new(e, e.opt_none(str_(e)), e.not_(dfalse(e)), e.v("vs")), ty(e))),
        ),
    )
    _fn_def(e, x, "h_tagged_declare", e.rec(e.p("name", str_(e))), ty(e))
    fn_impl(
        e,
        x,
        "h_tagged_declare",
        body(
            e,
            e.ret(
                e.mb.as_(_tagged_new(e, e.opt_some(str_(e), a(e, "name")), dfalse(e), e.list_new(_variant_t(e))), ty(e))
            ),
        ),
    )
    _fn_def(e, x, "h_tagged_impl", e.rec(e.p("ty", ty(e)), e.p("variants", _variants_t(e))), tm.unit_t(e))
    fn_impl(
        e,
        x,
        "h_tagged_impl",
        body(
            e,
            *_canonical(e, a(e, "variants"), kv=True),
            e.call_m(reinterpret(e, a(e, "ty"), "jt_tagged"), "set_variants", e.v("vs")),
            e.ret(e.tup()),
        ),
    )
    _fn_def(e, x, "h_record_declare", e.rec(e.p("name", str_(e))), ty(e))
    fn_impl(
        e,
        x,
        "h_record_declare",
        body(
            e,
            e.ret(
                e.mb.as_(
                    mk(
                        e,
                        "jt_rec",
                        e.p("id", tm.fresh_unique(e)),
                        e.p("named", e.opt_some(str_(e), a(e, "name"))),
                        e.p("impl", dfalse(e)),
                        e.p("keys", e.list_new(e.mb.types_constkey())),
                        e.p("elems", e.list_new(ty(e))),
                    ),
                    ty(e),
                )
            ),
        ),
    )
    _fn_def(e, x, "h_record_impl", e.rec(e.p("rec", ty(e)), e.p("fields", _variants_t(e))), tm.unit_t(e))
    fn_impl(
        e,
        x,
        "h_record_impl",
        body(
            e,
            *_canonical(e, a(e, "fields")),
            e.call_m(
                reinterpret(e, a(e, "rec"), "jt_rec"),
                "set_fields",
                e.rec(e.p("keys", e.v("keys")), e.p("elems", e.v("elems"))),
            ),
            e.ret(e.tup()),
        ),
    )
    _fn_def(e, x, "h_variant", e.rec(e.p("ty", ty(e)), e.p("key", e.mb.types_constkey())), ty(e))
    fn_impl(
        e,
        x,
        "h_variant",
        body(
            e,
            e.let("i", e.rec(e.p("v", e.int_of(0)))),
            e.let("found", e.list_new(ty(e))),
            e.foreach(
                e.call_m(reinterpret(e, a(e, "ty"), "jt_tagged"), "variants", e.tup()),
                "vr",
                e.seq(
                    e.if_only(
                        e.eq(e.fld(e.v("vr"), "key"), a(e, "key")),
                        push(
                            e,
                            e.v("found"),
                            e.mb.as_(
                                mk(
                                    e,
                                    "jt_variant",
                                    e.p("ty", a(e, "ty")),
                                    e.p("key", a(e, "key")),
                                    e.p("index", e.fld(e.v("i"), "v")),
                                    e.p("payload", e.fld(e.v("vr"), "ty")),
                                ),
                                ty(e),
                            ),
                        ),
                    ),
                    e.incr(e.fld(e.v("i"), "v")),
                ),
            ),
            e.if_only(
                e.eq(_count(e, e.v("found")), e.int_of(0)),
                e.mb.panic(e.cat(e.s("js h_variant: the tagged union has no variant "), tm.key_str(e, a(e, "key")))),
            ),
            e.ret(e.call_m(e.v("found"), "get", e.int_of(0))),
        ),
    )
    _fn_def(e, x, "h_object", e.rec(e.p("name", str_(e))), ty(e))
    fn_impl(
        e,
        x,
        "h_object",
        body(
            e,
            e.ret(
                e.mb.as_(
                    mk(
                        e,
                        "jt_obj",
                        e.p("id", tm.fresh_unique(e)),
                        e.p("name", a(e, "name")),
                        e.p("fields", e.list_new(_member_t(e))),
                        e.p("methods", e.list_new(_member_t(e))),
                        e.p("index", e.list_new(_member_t(e))),
                        e.p(
                            "artifact_id",
                            e.opt_none(e.mb.builtin("types", "artifact_id_source")),
                        ),
                    ),
                    ty(e),
                )
            ),
        ),
    )
    _fn_def(e, x, "h_array", e.rec(e.p("elem", ty(e))), ty(e))
    fn_impl(
        e,
        x,
        "h_array",
        body(e, e.ret(e.mb.as_(mk(e, "jt_array", e.p("elem", a(e, "elem"))), ty(e)))),
    )
    _fn_def(e, x, "h_union", e.rec(e.p("variants", _variants_t(e))), ty(e))
    fn_impl(
        e,
        x,
        "h_union",
        body(
            e,
            e.ret(e.mb.as_(mk(e, "jt_union", e.p("variants", a(e, "variants"))), ty(e))),
        ),
    )
    _fn_def(
        e,
        x,
        "h_members",
        e.rec(
            e.p("object", ty(e)),
            e.p("fields", e.list_type(_declared_t(e))),
            e.p("methods", e.list_type(_declared_t(e))),
        ),
        tm.unit_t(e),
    )
    fn_impl(
        e,
        x,
        "h_members",
        body(
            e,
            e.let("oo", reinterpret(e, a(e, "object"), "jt_obj")),
            *[
                e.foreach(
                    a(e, kind),
                    "en",
                    e.call_m(
                        e.v("oo"),
                        "add_" + kind,
                        _member_declared(e, e.fld(e.v("en"), "name"), e.fld(e.v("en"), "ty")),
                    ),
                )
                for kind in ["fields", "methods"]
            ],
            e.ret(e.tup()),
        ),
    )


def _same_types(e, xs, ys):
    """Whether the type lists `xs` and `ys` are pairwise equal."""
    return body(
        e,
        count_let(e, "__n1"),
        count_loop(e, "__n1", xs),
        count_let(e, "__n2"),
        count_loop(e, "__n2", ys),
        e.if_only(
            e.not_(e.eq(e.fld(e.v("__n1"), "v"), e.fld(e.v("__n2"), "v"))),
            ret_m(e, dfalse(e)),
        ),
        e.let("__i", e.rec(e.p("v", e.int_of(0)))),
        e.foreach(
            xs,
            "__x",
            e.seq(
                e.if_only(
                    e.not_(
                        is_equal(
                            e,
                            xx(e),
                            e.v("__x"),
                            e.call_m(ys, "get", e.fld(e.v("__i"), "v")),
                        )
                    ),
                    ret_m(e, dfalse(e)),
                ),
                e.incr(e.fld(e.v("__i"), "v")),
            ),
        ),
        e.ret(e.not_(dfalse(e))),
    )


def _same_opt_type(e, a_, b_):
    """Whether the optional types `a_` and `b_` are both absent or both the same type."""
    return e.if_else(
        e.fld(a_, "is_some"),
        and_b(
            e,
            e.fld(b_, "is_some"),
            is_equal(e, xx(e), e.fld(a_, "value"), e.fld(b_, "value")),
        ),
        e.not_(e.fld(b_, "is_some")),
    )


def _callable_type(e, x, obj, desc, marker, is_new):
    """A js function (`jt_fn{params, ret}`, `ret` possibly `void`) or constructor (`jt_ctor{params, ret}`): a call
    converts each argument to its parameter's type; a constructor's call is `new`."""
    _js_type(
        e,
        x,
        obj,
        e.seq(
            e.let("__ds", e.list_new(str_(e))),
            e.foreach(in_(e, "params"), "__p", push(e, e.v("__ds"), ty_desc(e, e.v("__p")))),
            e.ret(
                e.cat(
                    e.s(desc + "("),
                    e.join(e.v("__ds"), ", "),
                    e.s(") -> "),
                    ty_desc(e, in_(e, "ret")),
                )
            ),
        ),
        marker,
        [asp_id(e, "function"), op_id(e, "eq"), op_id(e, "ne")],
        body(e, e.ret(is_equal(e, xx(e), outer(e), src_type(e)))),
        body(e, e.ret(ok_cve(e, a(e, "cv")))),
        body(
            e,
            e.if_only(e.not_(has(e, xx(e), a(e, "other"), marker)), ret_m(e, dfalse(e))),
            e.if_only(
                e.not_(
                    is_equal(
                        e,
                        xx(e),
                        in_(e, "ret"),
                        acc(e, xx(e), a(e, "other"), marker, "ret"),
                    )
                ),
                ret_m(e, dfalse(e)),
            ),
            e.if_only(
                e.not_(
                    _same_opt_type(
                        e,
                        in_(e, "throws"),
                        acc(e, xx(e), a(e, "other"), marker, "throws"),
                    )
                ),
                ret_m(e, dfalse(e)),
            ),
            e.ret(_same_types(e, in_(e, "params"), acc(e, xx(e), a(e, "other"), marker, "params"))),
        ),
        e.dstr("function"),
        [
            ("params", in_(e, "params")),
            ("ret", in_(e, "ret")),
            ("throws", in_(e, "throws")),
        ],
    )
    _eq_impls(e, x, obj)
    call = _cat(
        e,
        "new " if is_new else "",
        _jv_expr(e, e.v("f")),
        "(",
        e.join(e.fld(e.v("args"), "exprs"), ", "),
        ")",
    )
    x.append(
        e.impl_interface(
            e.v(obj),
            asp_iface(e, "function"),
            e.p(
                "call",
                body(
                    e,
                    *deferred_m(
                        e,
                        cve_t(e),
                        ("f", cast_value(e, xx(e), loc(e), outer(e), a(e, "function"))),
                        ("args", _args_of(e, in_(e, "params"))),
                    ),
                    e.let("out", _insts_new(e)),
                    _append_code(e, e.v("out"), cve_code(e, e.v("f"))),
                    _append_code(e, e.v("out"), e.fld(e.v("args"), "code")),
                    e.if_only(
                        has(e, xx(e), in_(e, "ret"), "jvoid_m"),
                        e.seq(
                            push(e, e.v("out"), _inst(e, _cat(e, call, ";"), loc(e))),
                            ret_m(e, ok_cve(e, cv_no(e, _code_of(e, e.v("out"))))),
                        ),
                    ),
                    e.let("r", _fresh(e, _xmod(e))),
                    push(
                        e,
                        e.v("out"),
                        _inst(e, _cat(e, "var ", e.v("r"), " = ", call, ";"), loc(e)),
                    ),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                _code_of(e, e.v("out")),
                                _jval(e, in_(e, "ret"), e.v("r"), True),
                            ),
                        )
                    ),
                ),
            ),
            e.p("exception_type", in_(e, "throws")),
        )
    )


def _global_type(e, x):
    """`jglobal{name, ty}`: the type of a declaration naming the js variable or global `name` of type `ty` (its
    values are empties: the declaration is the lowering wrapper over the type). It stands in for `ty`
    (`_stand_in_dispatch`): used, it is that variable, a place.
    """
    self_type(
        e,
        x,
        "jglobal",
        e.cat(e.s("js global "), in_(e, "name"), e.s(": "), ty_desc(e, in_(e, "ty"))),
        _stand_in_dispatch(e, "jglobal_m", in_(e, "ty")),
        can_cast_from_self(e),
        cast_from_self(e),
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), a(e, "dest_type")),
                    type_can_cast_from(e, xx(e), loc(e), a(e, "dest_type"), in_(e, "ty")),
                )
            ),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), a(e, "dest_type")),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.ret(
                cast_value(
                    e,
                    xx(e),
                    loc(e),
                    a(e, "dest_type"),
                    cv_of(
                        e,
                        cve_code(e, a(e, "cv")),
                        _jval(e, in_(e, "ty"), in_(e, "name"), False, True),
                    ),
                )
            ),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "jglobal_m"),
                    is_equal(
                        e,
                        xx(e),
                        in_(e, "ty"),
                        acc(e, xx(e), a(e, "other"), "jglobal_m", "ty"),
                    ),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("jglobal"),
            t(e, "jglobal_m"),
            e.p("name", in_(e, "name")),
            e.p("ty", in_(e, "ty")),
        )
    )


def _fdep_fields(e):
    return [
        ("id", tm.unique_t(e)),
        ("name", str_(e)),
        ("params", e.list_type(str_(e))),
        ("ty", ty(e)),
        ("cell", t(e, "jcell")),
    ]


def _fdep_type(e, x):
    """`jfdep{id, name, params, ty, cell}`: a function dependency (`func_declare{name, params, ty}`, given its
    body once by `func_impl{dep, body}`, compiled then into its cell's unit, in a builder of its own), module-free:
    its values are empties (the dependency is the lowering wrapper over the type), standing in for `ty`
    (`_stand_in_dispatch`); used in a body, the builder records the cell (the assembler takes the unit from it) and it
    is the function symbol by identity (a dependency never implemented is found at assembly); its body's compile
    errors are the first use's.
    """
    fields = _fdep_fields(e)
    def_obj(
        e,
        x,
        "jfdep",
        "js function dependency",
        e.rec(*[e.p(f, ft) for f, ft in fields]),
    )
    x.append(e.impl_interface(e.v("jfdep"), t(e, "jfdep_m"), *[e.p(f, in_(e, f)) for f, _ in fields]))
    self_type(
        e,
        x,
        "jfdep",
        e.cat(
            e.s("js function dependency "),
            in_(e, "name"),
            e.s(": "),
            ty_desc(e, in_(e, "ty")),
        ),
        _stand_in_dispatch(e, "jfdep_m", in_(e, "ty")),
        can_cast_from_self(e),
        cast_from_self(e),
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), a(e, "dest_type")),
                    type_can_cast_from(e, xx(e), loc(e), a(e, "dest_type"), in_(e, "ty")),
                )
            ),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), a(e, "dest_type")),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            # (a dependency used before it is implemented is found at assembly: `jneeds.gather`)
            e.let("mod", _xmod(e)),
            e.if_only(
                e.not_(e.eq(e.fld(e.call_m(in_(e, "cell"), "errs", e.tup()), "len"), e.int_of(0))),
                ret_m(e, e.eresult_errs(cve_t(e), e.call_m(in_(e, "cell"), "errs", e.tup()))),
            ),
            e.call_m(e.v("mod"), "use_cell", e.rec(e.p("cell", in_(e, "cell")), e.p("loc", loc(e)))),
            e.let("sym", _sym_of(e, in_(e, "name"), in_(e, "id"))),
            e.ret(
                cast_value(
                    e,
                    xx(e),
                    loc(e),
                    a(e, "dest_type"),
                    cv_of(e, cve_code(e, a(e, "cv")), _jval(e, in_(e, "ty"), e.v("sym"))),
                )
            ),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "jfdep_m"),
                    e.eq(in_(e, "id"), acc(e, xx(e), a(e, "other"), "jfdep_m", "id")),
                )
            ),
        ),
    )
    tm.dep_declare_impl(
        e,
        x,
        "jfdep",
        "js",
        declare_fields=(e.p("cell", tm.cell_new(e, "jcell", e.v("__fid"), a(e, "name"))),),
        compile_body=lambda e, field: tm.dep_compile(
            e, _DEP, field, lambda errs: e.seq(e.call_m(field("cell"), "set_errs", errs), e.seq())
        ),
    )


# The typed arrays a data dependency may be (`_ddep_type`), by constructor name: their elements' range. A value is a
# host `int`, so the element types holding wider values (Uint32Array, the 64-bit ones) are absent.
TYPED_ARRAYS = [
    ("Int8Array", -128, 127),
    ("Uint8Array", 0, 255),
    ("Int16Array", -32768, 32767),
    ("Uint16Array", 0, 65535),
    ("Int32Array", -2147483648, 2147483647),
]


def _ddep_fields(e):
    return [
        ("id", tm.unique_t(e)),
        ("name", str_(e)),
        ("ty", ty(e)),
        ("values", e.list_type(int_t(e))),
        ("cell", t(e, "jcell")),
    ]


def _ddep_type(e, x):
    """`jddep{id, name, ty, values, cell}`: constant data as a dependency (`data_dep{name, ty, values}`), module-free:
    the typed array `ty` (an object type named after one of TYPED_ARRAYS' constructors, `uint8array`/`int32array`'s
    types) holding the integers `values`. Its values are empties (the dependency is the lowering wrapper over the
    type) standing in for `ty` (`_stand_in_dispatch`): used in a body, the dependency is a unit of its own (its cell,
    like a function dependency's: one line, `const <symbol> = new <ty>([values]);`, the symbol by identity), the body
    records the cell (the assembler renders each unit once, among the functions) and the use is the symbol, the same
    array every time (never a copy). A value out of the element type's range is the use's error (`h_ddep_init`, kept
    in the cell: every use fails with it)."""
    fields = _ddep_fields(e)
    _fn_def(
        e,
        x,
        "h_ddep_init",
        e.rec(e.p("xx", xx_t(e)), e.p("loc", loc_t(e)), e.p("ty", ty(e)), e.p("values", e.list_type(int_t(e)))),
        str_(e),
    )
    tm.fn_fails(e, "h_ddep_init")
    known = ", ".join(n for n, _, _ in TYPED_ARRAYS)
    checks = [
        e.if_only(
            e.eq(e.v("tname"), e.s(name)),
            e.seq(
                e.mb.set(_cv(e, "lo"), e.int_of(lo)),
                e.mb.set(_cv(e, "hi"), e.int_of(hi)),
                e.mb.set(_cv(e, "known"), tm.dtrue(e)),
            ),
        )
        for name, lo, hi in TYPED_ARRAYS
    ]
    fn_impl(
        e,
        x,
        "h_ddep_init",
        body(
            e,
            e.if_only(
                e.not_(has(e, xx(e), a(e, "ty"), "jobj_m")),
                tm.fail_err(
                    e, loc(e), e.cat(e.s("js data_dep ty must be a typed array type, not "), ty_desc(e, a(e, "ty")))
                ),
            ),
            e.let("tname", acc(e, xx(e), a(e, "ty"), "jobj_m", "name")),
            _cell(e, "lo", e.int_of(0)),
            _cell(e, "hi", e.int_of(0)),
            _cell(e, "known", tm.dfalse(e)),
            *checks,
            e.if_only(
                e.not_(_cv(e, "known")),
                tm.fail_err(
                    e,
                    loc(e),
                    e.cat(e.s("js data_dep ty must be a typed array type (" + known + "), not "), e.v("tname")),
                ),
            ),
            # every value is checked before any failure leaves: the errors of all of them are the use's
            tm.gather_let(e, "__ddc"),
            e.let("texts", e.list_new(str_(e))),
            e.foreach(
                a(e, "values"),
                "v",
                e.seq(
                    e.if_only(
                        or_b(
                            e,
                            e.mb.operator_lt(e.v("v"), _cv(e, "lo")),
                            e.mb.operator_gt(e.v("v"), _cv(e, "hi")),
                        ),
                        e.seq(
                            *tm.err_push(
                                e,
                                "__ddc",
                                e.cat(
                                    e.s("js data_dep value "),
                                    to_str(e, e.v("v")),
                                    e.s(" is out of range for "),
                                    e.v("tname"),
                                ),
                            )
                        ),
                    ),
                    push(e, e.v("texts"), to_str(e, e.v("v"))),
                ),
            ),
            tm.fail_if_any(e, e.v("__ddc")),
            e.ret(e.cat(e.s("new "), e.v("tname"), e.s("(["), e.join(e.v("texts"), ","), e.s("])"))),
        ),
    )
    def_obj(e, x, "jddep", "js data dependency", e.rec(*[e.p(f, ft) for f, ft in fields]))
    x.append(e.impl_interface(e.v("jddep"), t(e, "jddep_m"), *[e.p(f, in_(e, f)) for f, _ in fields]))
    self_type(
        e,
        x,
        "jddep",
        e.cat(e.s("js data dependency "), in_(e, "name"), e.s(": "), ty_desc(e, in_(e, "ty"))),
        _stand_in_dispatch(e, "jddep_m", in_(e, "ty")),
        can_cast_from_self(e),
        cast_from_self(e),
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), a(e, "dest_type")),
                    type_can_cast_from(e, xx(e), loc(e), a(e, "dest_type"), in_(e, "ty")),
                )
            ),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), a(e, "dest_type")),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.let("mod", _xmod(e)),
            e.let("cell", in_(e, "cell")),
            e.let("sym", tm.sym_of(e, in_(e, "name"), in_(e, "id"), "$")),
            e.if_only(
                and_b(
                    e,
                    e.not_(e.fld(e.call_m(e.v("cell"), "unit", e.tup()), "is_some")),
                    e.eq(e.fld(e.call_m(e.v("cell"), "errs", e.tup()), "len"), e.int_of(0)),
                ),
                e.seq(
                    e.let(
                        "init",
                        e.match_er(
                            hf_rec(
                                e,
                                "h_ddep_init",
                                e.p("xx", xx(e)),
                                e.p("loc", loc(e)),
                                e.p("ty", in_(e, "ty")),
                                e.p("values", in_(e, "values")),
                            ),
                            "__i",
                            e.v("__i"),
                            e.seq(
                                e.call_m(e.v("cell"), "set_errs", e.v("__i")),
                                ret_m(e, e.eresult_errs(cve_t(e), e.v("__i"))),
                            ),
                        ),
                    ),
                    # the unit's needs: its own (the assembler takes a unit from the needs listing it)
                    e.let(
                        "__dn",
                        mk(
                            e,
                            "jneeds",
                            e.p("id", tm.fresh_unique(e)),
                            e.p("funcs", e.list_new(lt(e, "jfunc"))),
                            e.p("stmts", _text_new(e)),
                            e.p("uses", e.list_new(lt(e, "jdepuse"))),
                        ),
                    ),
                    e.let("__dt", _text_new(e)),
                    _add_plain(e, e.v("__dt"), e.cat(e.s("const "), e.v("sym"), e.s(" = "), e.v("init"), e.s(";"))),
                    e.let(
                        "__du",
                        mk(
                            e,
                            "jfunc",
                            e.p("sym", e.v("sym")),
                            e.p("name", in_(e, "name")),
                            e.p("text", e.v("__dt")),
                            e.p("needs", tm.obj_value(e, "jneeds", e.v("__dn"))),
                        ),
                    ),
                    push(e, e.call_m(e.v("__dn"), "funcs", e.tup()), e.v("__du")),
                    e.call_m(e.v("cell"), "set_unit", tm.obj_value(e, "jfunc", e.v("__du"))),
                ),
            ),
            e.if_only(
                e.not_(e.eq(e.fld(e.call_m(e.v("cell"), "errs", e.tup()), "len"), e.int_of(0))),
                ret_m(e, e.eresult_errs(cve_t(e), e.call_m(e.v("cell"), "errs", e.tup()))),
            ),
            e.call_m(e.v("mod"), "use_cell", e.rec(e.p("cell", e.v("cell")), e.p("loc", loc(e)))),
            e.ret(
                cast_value(
                    e,
                    xx(e),
                    loc(e),
                    a(e, "dest_type"),
                    cv_of(e, cve_code(e, a(e, "cv")), _jval(e, in_(e, "ty"), e.v("sym"))),
                )
            ),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "jddep_m"),
                    e.eq(in_(e, "id"), acc(e, xx(e), a(e, "other"), "jddep_m", "id")),
                )
            ),
        ),
    )
    # `data_dep{name, ty, values}`: the dependency, as its lowering wrapper (a host value; lowered into a body, the
    # array)
    _fn_def(
        e,
        x,
        "c_data_dep",
        e.rec(e.p("name", str_(e)), e.p("ty", ty(e)), e.p("values", e.list_type(int_t(e)))),
        e.mb.eval_value(),
    )
    fn_impl(
        e,
        x,
        "c_data_dep",
        body(
            e,
            e.ret(
                tm.lower_wrap(
                    e,
                    e.mb.labeled(
                        "__dd",
                        e.seq(
                            e.let("__did", tm.fresh_unique(e)),
                            e.mb.return_to(
                                "__dd",
                                mk(
                                    e,
                                    "jddep",
                                    e.p("id", e.v("__did")),
                                    e.p("name", a(e, "name")),
                                    e.p("ty", a(e, "ty")),
                                    e.p("values", a(e, "values")),
                                    e.p("cell", tm.cell_new(e, "jcell", e.v("__did"), a(e, "name"))),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )


def _artifact_id_opt_t(e):
    return e.call(e.mb.types_option(), e.mb.builtin("types", "artifact_id_source"))


def _obj_exporter(e, x):
    """The artifact exporter of declared object types (`jobj_exporter`). An object type may refer to itself through its
    members, so it exports independently, the way the compiler's own recursive types do: the first export reserves
    the type's artifact id (kept on the type) and stores its body, any later one (a cycle back to it) is a reference
    to that id. The body's data is `{name, fields, methods}`, each member `{name, ty}` with `ty` the member type's
    artifact; its exporter is this exporter object. Import creates the type, registers it under its id before
    importing the member types (so a cycle back resolves to it), then attaches the members.
    """
    art_t = e.mb.builtin("types", "artifact")
    obj_t = e.mb.builtin("types", "object")
    json_t = e.mb.builtin("types", "json_value")
    ix = e.fld(xx(e), "vx", "ix")
    exporter_iface = e.eval_builtin("artifact_exporter")

    def json_str(v):
        return e.call(e.eval_builtin("json_string"), v)

    def member_json(kind):
        """The members `kind` of `o` as a json array, an eresult: every member is exported before any failure
        leaves, the errors of all of them together."""
        c = "__mjc_" + kind
        whole = "__mjw_" + kind
        part = "__mjp_" + kind
        fail = tm.fail_collect(e, c, e.mb.return_label(part))
        return e.mb.labeled(
            whole,
            e.seq(
                tm.gather_let(e, c),
                e.let("__arr", e.list_new(json_t)),
                e.foreach(
                    e.call_m(e.v("o"), kind, e.tup()),
                    "mb",
                    e.mb.labeled(
                        part,
                        e.seq(
                            e.let(
                                "ex",
                                bim(
                                    e,
                                    e.mb.eval_type(),
                                    "artifact_exporter",
                                    e.fld(e.v("mb"), "ty"),
                                    xx(e),
                                ),
                            ),
                            e.if_only(
                                e.not_(e.fld(e.v("ex"), "is_some")),
                                fail(
                                    e.cat(
                                        e.s("js: member type of "),
                                        e.fld(e.v("mb"), "name"),
                                        e.s(" cannot be exported"),
                                    )
                                ),
                            ),
                            e.let(
                                "ma",
                                tm.unwrap_or(
                                    e,
                                    bim(
                                        e,
                                        exporter_iface,
                                        "export",
                                        e.fld(e.v("ex"), "value"),
                                        e.rec(
                                            e.p("xx", xx(e)),
                                            e.p("loc", loc(e)),
                                            e.p("value", as_object(e, e.fld(e.v("mb"), "ty"))),
                                        ),
                                    ),
                                    fail,
                                ),
                            ),
                            push(
                                e,
                                e.v("__arr"),
                                e.call(
                                    e.eval_builtin("json_object"),
                                    e.map_new(
                                        str_(e),
                                        json_t,
                                        e.p("name", json_str(e.fld(e.v("mb"), "name"))),
                                        e.p("ty", e.call(e.eval_builtin("artifact_json_encode"), e.v("ma"))),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                e.if_only(
                    e.not_(e.eq(e.fld(e.v(c), "len"), e.int_of(0))),
                    e.mb.return_to(whole, e.eresult_errs(json_t, e.v(c))),
                ),
                e.mb.return_to(whole, e.eresult_ok(json_t, e.call(e.eval_builtin("json_array"), e.v("__arr")))),
            ),
        )

    def json_get(obj, key, kind):
        return e.call(
            e.mb.must_reinterpret(),
            e.tup(
                e.fld(e.call_m(obj, "get", e.s(key)), "value"),
                e.mb.builtin("types", kind),
            ),
        )

    x.append(
        e.impl_interface(
            e.v("jobj_exporter"),
            exporter_iface,
            e.p(
                "export",
                body(
                    e,
                    e.let("o", reinterpret(e, a(e, "value"), "jt_obj")),
                    e.let("known", e.call_m(e.v("o"), "artifact_id", e.tup())),
                    e.if_only(
                        e.fld(e.v("known"), "is_some"),
                        ret_m(
                            e,
                            e.eresult_ok(
                                art_t,
                                e.call(
                                    e.eval_builtin("artifact_ref"),
                                    e.fld(e.v("known"), "value"),
                                ),
                            ),
                        ),
                    ),
                    e.let(
                        "id",
                        bim(
                            e,
                            e.eval_builtin("artifacts"),
                            "reserve_id",
                            e.fld(ix, "artifacts"),
                            e.call_m(ix, "compile_id", e.tup()),
                        ),
                    ),
                    e.call_m(e.v("o"), "set_artifact_id", e.v("id")),
                    # the identity, exported as the unique's own artifact: the exporter of the unique value (its
                    # constant form's artifact aspect), not of the unique type
                    e.let(
                        "uex",
                        tm.bim0(
                            e,
                            tm.asp_iface(e, "artifact"),
                            "exporter",
                            e.fld(
                                tm.lookup(
                                    e,
                                    xx(e),
                                    tm.bim(
                                        e,
                                        tm.asp_iface(e, "dynamic_const"),
                                        "const_form",
                                        e.fld(
                                            tm.lookup(
                                                e,
                                                xx(e),
                                                tm.unique_t(e),
                                                tm.asp_iface(e, "dynamic_const"),
                                            ),
                                            "value",
                                        ),
                                        xx(e),
                                    ),
                                    tm.asp_iface(e, "artifact"),
                                ),
                                "value",
                            ),
                        ),
                    ),
                    # The body names this exporter object: its own artifact, inline or by reference.
                    # An instance's data exports through its type's `artifact` aspect (as `artifact_exporter_impl`).
                    e.let(
                        "sdc",
                        e.fld(
                            lookup(
                                e,
                                xx(e),
                                lt(e, "jobj_exporter"),
                                asp_iface(e, "dynamic_const"),
                            ),
                            "value",
                        ),
                    ),
                    e.let(
                        "scf",
                        bim(
                            e,
                            asp_iface(e, "dynamic_const"),
                            "const_form",
                            e.v("sdc"),
                            xx(e),
                        ),
                    ),
                    e.let(
                        "sx",
                        e.opt_some(
                            exporter_iface,
                            bim0(
                                e,
                                asp_iface(e, "artifact"),
                                "exporter",
                                e.fld(
                                    lookup(e, xx(e), e.v("scf"), asp_iface(e, "artifact")),
                                    "value",
                                ),
                            ),
                        ),
                    ),
                    # the members and the identity and exporter artifacts export before any failure leaves: their
                    # errors together
                    *deferred_m(
                        e,
                        art_t,
                        ("fj", member_json("fields")),
                        ("mj", member_json("methods")),
                        ("xj", member_json("index")),
                        (
                            "ida",
                            bim(
                                e,
                                exporter_iface,
                                "export",
                                e.v("uex"),
                                e.rec(
                                    e.p("xx", xx(e)),
                                    e.p("loc", loc(e)),
                                    e.p(
                                        "value",
                                        as_object(e, e.call_m(e.v("o"), "id", e.tup())),
                                    ),
                                ),
                            ),
                        ),
                        (
                            "sa",
                            bim(
                                e,
                                exporter_iface,
                                "export",
                                e.fld(e.v("sx"), "value"),
                                e.rec(
                                    e.p("xx", xx(e)),
                                    e.p("loc", loc(e)),
                                    e.p("value", as_object(e, outer(e))),
                                ),
                            ),
                        ),
                    ),
                    e.let(
                        "data",
                        e.call(
                            e.eval_builtin("json_object"),
                            e.map_new(
                                str_(e),
                                json_t,
                                e.p(
                                    "id",
                                    e.call(
                                        e.eval_builtin("artifact_json_encode"),
                                        e.v("ida"),
                                    ),
                                ),
                                e.p(
                                    "name",
                                    json_str(e.call_m(e.v("o"), "name", e.tup())),
                                ),
                                e.p("fields", e.v("fj")),
                                e.p("methods", e.v("mj")),
                                e.p("index", e.v("xj")),
                            ),
                        ),
                    ),
                    e.let(
                        "bex",
                        e.match_er(
                            e.call(
                                e.mb.reinterpret(),
                                e.tup(
                                    loc(e),
                                    e.v("sa"),
                                    e.mb.builtin("types", "artifact_inline"),
                                ),
                            ),
                            "__i",
                            e.call(
                                e.eval_builtin("artifact_body_exporter_body"),
                                e.fld(e.v("__i"), "body"),
                            ),
                            e.call(
                                e.eval_builtin("artifact_body_exporter_source_ref"),
                                e.fld(
                                    e.call(
                                        e.mb.must_reinterpret(),
                                        e.tup(
                                            e.v("sa"),
                                            e.mb.builtin("types", "artifact_ref"),
                                        ),
                                    ),
                                    "id",
                                ),
                            ),
                        ),
                    ),
                    bim(
                        e,
                        e.eval_builtin("artifacts"),
                        "set",
                        e.fld(ix, "artifacts"),
                        e.rec(
                            e.p("id", e.v("id")),
                            e.p(
                                "body",
                                e.call(
                                    e.eval_builtin("artifact_body"),
                                    e.rec(
                                        e.p("data", e.v("data")),
                                        e.p("exporter", e.v("bex")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.ret(e.eresult_ok(art_t, e.call(e.eval_builtin("artifact_ref"), e.v("id")))),
                ),
            ),
            e.p(
                "import_from_data",
                body(
                    e,
                    e.let(
                        "entries",
                        e.call(
                            e.mb.must_reinterpret(),
                            e.tup(a(e, "data"), e.mb.builtin("types", "json_object")),
                        ),
                    ),
                    e.let(
                        "o",
                        mk(
                            e,
                            "jt_obj",
                            e.p(
                                "id",
                                e.call(
                                    e.mb.must_reinterpret(),
                                    e.tup(
                                        unwrap_m(
                                            e,
                                            e.call(
                                                e.eval_builtin("artifact_import"),
                                                e.rec(
                                                    e.p("xx", xx(e)),
                                                    e.p("loc", loc(e)),
                                                    e.p(
                                                        "artifact",
                                                        e.call(
                                                            e.eval_builtin("artifact_json_decode"),
                                                            e.fld(
                                                                e.call_m(
                                                                    e.v("entries"),
                                                                    "get",
                                                                    e.s("id"),
                                                                ),
                                                                "value",
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                            obj_t,
                                        ),
                                        tm.unique_t(e),
                                    ),
                                ),
                            ),
                            e.p(
                                "name",
                                e.fld(
                                    json_get(e.v("entries"), "name", "json_string"),
                                    "value",
                                ),
                            ),
                            e.p("fields", e.list_new(_member_t(e))),
                            e.p("methods", e.list_new(_member_t(e))),
                            e.p("index", e.list_new(_member_t(e))),
                            e.p("artifact_id", a(e, "id")),
                        ),
                    ),
                    # A declaration's members may refer back to it: it is registered with the running import before
                    # they are imported (the compiler's early entry for cyclic artifacts).
                    e.if_only(
                        e.fld(a(e, "id"), "is_some"),
                        e.call(
                            e.eval_builtin("artifact_import_early"),
                            e.rec(
                                e.p("xx", xx(e)),
                                e.p("id", e.fld(a(e, "id"), "value")),
                                e.p("value", as_object(e, e.v("o"))),
                            ),
                        ),
                    ),
                    # every member is imported before any failure leaves: the errors of all of them together
                    tm.gather_let(e, "__imc"),
                    *[
                        e.foreach(
                            e.call_m(
                                json_get(e.v("entries"), kind, "json_array"),
                                "elements",
                                e.tup(),
                            ),
                            "el",
                            e.mb.labeled(
                                "__iml_" + kind,
                                e.seq(
                                    e.let(
                                        "me",
                                        e.call(
                                            e.mb.must_reinterpret(),
                                            e.tup(
                                                e.v("el"),
                                                e.mb.builtin("types", "json_object"),
                                            ),
                                        ),
                                    ),
                                    e.let(
                                        "mt",
                                        tm.unwrap_or(
                                            e,
                                            e.call(
                                                e.eval_builtin("artifact_import"),
                                                e.rec(
                                                    e.p("xx", xx(e)),
                                                    e.p("loc", loc(e)),
                                                    e.p(
                                                        "artifact",
                                                        e.call(
                                                            e.eval_builtin("artifact_json_decode"),
                                                            e.fld(
                                                                e.call_m(
                                                                    e.v("me"),
                                                                    "get",
                                                                    e.s("ty"),
                                                                ),
                                                                "value",
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                            tm.fail_collect(e, "__imc", e.mb.return_label("__iml_" + kind)),
                                        ),
                                    ),
                                    e.call_m(
                                        e.v("o"),
                                        "add_" + kind,
                                        _member_declared(
                                            e,
                                            e.fld(json_get(e.v("me"), "name", "json_string"), "value"),
                                            e.call(e.mb.must_reinterpret(), e.tup(e.v("mt"), ty(e))),
                                        ),
                                    ),
                                ),
                            ),
                        )
                        for kind in ["fields", "methods", "index"]
                    ],
                    e.if_only(
                        e.not_(e.eq(e.fld(e.v("__imc"), "len"), e.int_of(0))),
                        ret_m(e, e.eresult_errs(obj_t, e.v("__imc"))),
                    ),
                    e.ret(e.eresult_ok(obj_t, as_object(e, e.v("o")))),
                ),
            ),
        )
    )


def _member_t(e):
    """A host object's member: its key (a constkey: how a field is looked up), its js name (the host property: how
    the code reads it) and its type."""
    return e.rec(e.p("key", e.mb.types_constkey()), e.p("name", str_(e)), e.p("ty", ty(e)))


def _member_key(e, m):
    return e.fld(m, "key")


def _member_declared(e, name, ty_):
    """A declared member: `name` (its js name) is its key too (a declaration names the member outside)."""
    return e.seq(
        e.let("__md", name),
        e.ret(
            e.rec(
                e.p("key", e.mb.as_(e.v("__md"), e.mb.types_constkey())),
                e.p("name", e.v("__md")),
                e.p("ty", ty_),
            )
        ),
    )


def _declared_t(e):
    """A declared member as host code hands it (`h_members`): its js name and its type; the name is its key."""
    return e.rec(e.p("name", str_(e)), e.p("ty", ty(e)))


def _member_in(e, members, key):
    """The member `key` of `members`, known to be there (a checked implementation's)."""
    return e.fld(tm.member_find(e, members, _member_t(e), lambda m: _member_key(e, m), key), "value", "m")


def _members_t(e):
    return e.list_type(_member_t(e))


def _variant_t(e):
    """A union's variant: its key (any constkey) and its type."""
    return e.rec(e.p("key", e.mb.types_constkey()), e.p("ty", ty(e)))


def _variants_t(e):
    return e.list_type(_variant_t(e))


def _method_value(e, recv_cv, form, sig):
    """A method value over the receiver `recv_cv`: typed `jt_method{form, sig}`, its expression the receiver's."""
    return cv_of(
        e,
        cve_code(e, recv_cv),
        _jval(
            e,
            mk(e, "jt_method", e.p("form", form), e.p("sig", sig)),
            _jv_expr(e, recv_cv),
        ),
    )


def _form_dot(e, name):
    return e.call(e.lower_v("jmf_dot"), e.rec(e.p("name", name)))


def _form_wrap(e, js):
    return e.call(e.lower_v("jmf_wrap"), e.rec(e.p("js", js)))


def _form_eq(e, fa, fb):
    """Whether two method forms are the same member or the same wrapping function."""
    no = e.mb.as_(e.b(False), bool_t(e))
    return e.match_of(
        fa,
        "fa",
        None,
        e.p(
            "dot",
            e.match_of(
                fb,
                "fb",
                no,
                e.p("dot", e.eq(e.fld(e.v("fa"), "name"), e.fld(e.v("fb"), "name"))),
            ),
        ),
        e.p(
            "wrap",
            e.match_of(
                fb,
                "fb",
                no,
                e.p("wrap", e.eq(e.fld(e.v("fa"), "js"), e.fld(e.v("fb"), "js"))),
            ),
        ),
    )


def _field_impl(e, x, obj, body_):
    x.append(
        e.impl_interface(
            e.v(obj),
            asp_iface(e, "field"),
            e.p("field", body_),
        )
    )


def _tuple_elems(e, cv, what):
    """Binds `elems` to the elements of the tuple value `cv`, else returns an error (the errors of every element
    together)."""
    return tm.tuple_elements_any(e, "js: " + what + " must be a tuple", cv, "elems")


def _rec_fields(e, label, key, fail):
    """In a definition's body: binds `keys` (constkeys, in canonical order) and `elems` (their js types)
    to the record of types of its field `key` (fields keyed by any constkeys), else leaves by `fail` (every
    field's errors together)."""
    return [
        e.let("fcv", _jgfn_field(e, key, fail)),
        e.let("frk", lookup(e, xx(e), cve_type(e, e.v("fcv")), asp_iface(e, "record"))),
        e.if_only(
            e.not_(e.fld(e.v("frk"), "is_some")),
            fail(label + " fields must be a record of types"),
        ),
        e.let("names", e.list_new(e.mb.types_constkey())),
        e.let("byname", e.map_new(e.mb.types_constkey(), ty(e))),
        # every field is checked before any failure leaves: the errors of all of them together
        *tm.parts_each(
            e,
            fail,
            "frf",
            lambda part: e.foreach(
                bim(
                    e,
                    asp_iface(e, "record"),
                    "take_fields",
                    e.fld(e.v("frk"), "value"),
                    e.rec(e.p("xx", xx(e)), e.p("loc", loc(e)), e.p("value", cve_value(e, e.v("fcv")))),
                ),
                "fen",
                part.block(
                    e.let("fkn", e.fld(e.v("fen"), "key")),
                    e.let("ftc", tm.unwrap_or(e, e.fld(e.v("fen"), "value"), part.fail)),
                    *tm.const_type_arg(e, label, e.v("ftc"), "ft", part.fail),
                    e.if_only(
                        e.not_(has(e, xx(e), e.v("ft"), "jtype_m")),
                        part.fail(e.cat(e.s(label + " fields must be js types, not "), ty_desc(e, e.v("ft")))),
                    ),
                    push(e, e.v("names"), e.v("fkn")),
                    e.call_m(e.v("byname"), "put", e.tup(e.v("fkn"), e.v("ft"))),
                ),
            ),
        ),
        e.let("keys", e.call(e.eval_builtin("constkeys_canonical"), e.v("names"))),
        e.let("elems", e.list_new(ty(e))),
        e.foreach(e.v("keys"), "k", push(e, e.v("elems"), e.call_m(e.v("byname"), "get", e.v("k")))),
    ]


def _record_type(e, x):
    """`js.record{fields}`: a record defined here (not a host object: `js.object` declares those), its fields keyed
    by any constkeys. A value is a js Array of the fields in canonical key order, so no field has a name in the
    emitted code; `r.k` reads a field (a place); a record with exactly its keys converts to it field by field."""
    keys = in_(e, "keys")
    elems = in_(e, "elems")
    _js_type(
        e,
        x,
        "jt_rec",
        e.mb.labeled(
            "__rd",
            e.seq(
                e.if_only(
                    e.fld(in_(e, "named"), "is_some"),
                    e.mb.return_to("__rd", e.fld(in_(e, "named"), "value")),
                ),
                e.let("ds", e.list_new(str_(e))),
                tm.zip_lists(
                    e,
                    keys,
                    elems,
                    "dk",
                    "dt",
                    ty(e),
                    push(e, e.v("ds"), e.cat(tm.key_str(e, e.v("dk")), e.s(": "), ty_desc(e, e.v("dt")))),
                ),
                e.mb.return_to("__rd", e.cat(e.s("js.record{"), e.join(e.v("ds"), ", "), e.s("}"))),
            ),
        ),
        "jrec_m",
        [asp_id(e, "field"), asp_id(e, "record")],
        body(
            e,
            e.if_only(is_equal(e, xx(e), outer(e), src_type(e)), ret_m(e, e.not_(dfalse(e)))),
            e.let("rk", lookup(e, xx(e), src_type(e), asp_iface(e, "record"))),
            e.if_only(e.not_(e.fld(e.v("rk"), "is_some")), ret_m(e, dfalse(e))),
            count_let(e, "rn"),
            e.foreach(
                bim0(e, asp_iface(e, "record"), "field_types", e.fld(e.v("rk"), "value")),
                "en",
                e.seq(
                    e.incr(e.fld(e.v("rn"), "v")),
                    e.let("pt", tm.member_type(e, keys, elems, e.fld(e.v("en"), "key"))),
                    e.if_only(e.not_(e.fld(e.v("pt"), "is_some")), ret_m(e, dfalse(e))),
                    e.if_only(
                        e.not_(
                            type_can_cast_from(e, xx(e), loc(e), e.fld(e.v("pt"), "value"), e.fld(e.v("en"), "value"))
                        ),
                        ret_m(e, dfalse(e)),
                    ),
                ),
            ),
            count_let(e, "kn"),
            count_loop(e, "kn", keys),
            e.ret(e.eq(e.fld(e.v("rn"), "v"), e.fld(e.v("kn"), "v"))),
        ),
        body(
            e,
            e.if_only(is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))), ret_m(e, ok_cve(e, a(e, "cv")))),
            e.let("rf", tm.composite_parts(e, a(e, "cv"), "record")),
            e.let("out", _insts_new(e)),
            _append_code(e, e.v("out"), cve_code(e, a(e, "cv"))),
            e.let("parts", e.list_new(str_(e))),
            # every field is converted before any failure leaves: the errors of all of them together
            *tm.parts_each(
                e,
                tm.fail_ret(e),
                "rcf",
                lambda part: tm.zip_lists(
                    e,
                    keys,
                    elems,
                    "fk",
                    "fty",
                    ty(e),
                    part.block(
                        e.let(
                            "fv",
                            tm.unwrap_or(
                                e,
                                cast_value(
                                    e,
                                    xx(e),
                                    loc(e),
                                    e.v("fty"),
                                    tm.unwrap_or(e, e.call_m(e.v("rf"), "get", e.v("fk")), part.fail),
                                ),
                                part.fail,
                            ),
                        ),
                        _append_code(e, e.v("out"), cve_code(e, e.v("fv"))),
                        push(e, e.v("parts"), _jv_expr(e, e.v("fv"))),
                    ),
                ),
            ),
            e.ret(
                ok_cve(
                    e,
                    cv_of(
                        e, _code_of(e, e.v("out")), _jval(e, outer(e), _cat(e, "[", e.join(e.v("parts"), ", "), "]"))
                    ),
                )
            ),
        ),
        body(
            e,
            e.if_only(e.not_(has(e, xx(e), a(e, "other"), "jrec_m")), ret_m(e, dfalse(e))),
            e.if_only(
                or_b(
                    e,
                    e.fld(in_(e, "named"), "is_some"),
                    acc(e, xx(e), a(e, "other"), "jrec_m", "nominal"),
                ),
                ret_m(
                    e,
                    e.eq(in_(e, "id"), acc(e, xx(e), a(e, "other"), "jrec_m", "id")),
                ),
            ),
            e.if_only(
                e.not_(tm.keys_equal(e, keys, acc(e, xx(e), a(e, "other"), "jrec_m", "keys"))),
                ret_m(e, dfalse(e)),
            ),
            tm.zip_lists(
                e,
                elems,
                acc(e, xx(e), a(e, "other"), "jrec_m", "elems"),
                "ea",
                "eb",
                ty(e),
                e.if_only(e.not_(is_equal(e, xx(e), e.v("ea"), e.v("eb"))), ret_m(e, dfalse(e))),
            ),
            e.ret(e.not_(dfalse(e))),
        ),
        e.dstr("object"),
        [("keys", keys), ("elems", elems), ("id", in_(e, "id")), ("nominal", e.fld(in_(e, "named"), "is_some"))],
    )
    # A record is its fields by key (a value is a js Array in canonical key order; a field reads its element).
    x.append(
        e.impl_interface(
            e.v("jt_rec"),
            asp_iface(e, "record"),
            e.p(
                "field_types",
                e.seq(
                    e.let("ft", e.map_new(e.mb.types_constkey(), ty(e))),
                    tm.zip_lists(
                        e, keys, elems, "fk", "fty", ty(e), e.call_m(e.v("ft"), "put", e.tup(e.v("fk"), e.v("fty")))
                    ),
                    e.ret(e.v("ft")),
                ),
            ),
            e.p(
                "take_fields",
                e.seq(
                    e.let("fs", e.map_new(e.mb.types_constkey(), er_cve_t(e))),
                    e.let("rv", reinterpret(e, a(e, "value"), "jval")),
                    count_let(e, "ri"),
                    tm.zip_lists(
                        e,
                        keys,
                        elems,
                        "pk",
                        "pt",
                        ty(e),
                        e.call_m(
                            e.v("fs"),
                            "put",
                            e.tup(
                                e.v("pk"),
                                e.eresult_ok(
                                    cve_t(e),
                                    cv_of(
                                        e,
                                        code_none(e, loc(e)),
                                        _jval(
                                            e,
                                            e.v("pt"),
                                            _cat(
                                                e,
                                                e.call_m(e.v("rv"), "expr", e.tup()),
                                                "[",
                                                to_str(e, e.fld(e.v("ri"), "v")),
                                                "]",
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        e.incr(e.fld(e.v("ri"), "v")),
                    ),
                    e.ret(e.v("fs")),
                ),
            ),
        )
    )
    x.append(
        e.method_impl(
            e.v("jt_rec"),
            "set_fields",
            e.rec(e.p("keys", e.list_type(e.mb.types_constkey())), e.p("elems", e.list_type(ty(e)))),
            e.option_type_none(),
            e.stage(
                e.seq(
                    e.if_only(
                        in_(e, "impl"),
                        e.mb.panic(
                            e.cat(e.s("js: record "), e.fld(in_(e, "named"), "value"), e.s(" is implemented twice"))
                        ),
                    ),
                    e.mb.set(in_(e, "keys"), a(e, "keys")),
                    e.mb.set(in_(e, "elems"), a(e, "elems")),
                    e.mb.set(in_(e, "impl"), e.mb.as_(e.b(True), bool_t(e))),
                ),
            ),
        )
    )
    _field_impl(
        e,
        x,
        "jt_rec",
        body(
            e,
            _recv_res(e),
            e.let("key", a(e, "key")),
            e.let("ix", tm.member_index(e, keys, e.v("key"))),
            e.let("pt", tm.member_type(e, keys, elems, e.v("key"))),
            e.if_only(
                e.not_(e.fld(e.v("pt"), "is_some")),
                _key_miss(e, e.cat(e.s("js: the record has no field "), tm.key_str(e, e.v("key")))),
            ),
            e.let("v", unwrap_cve_m(e, e.v("v__r"))),
            e.ret(
                ok_cve(
                    e,
                    cv_of(
                        e,
                        cve_code(e, e.v("v")),
                        _jval(
                            e,
                            e.fld(e.v("pt"), "value"),
                            _cat(e, _jv_expr(e, e.v("v")), "[", to_str(e, e.v("ix")), "]"),
                            False,
                            True,
                        ),
                    ),
                )
            ),
        ),
    )


def _array_at_type(e, x):
    """`a.at(i)` on a js array: the bound method, its call the element `a[i]` (a place)."""
    tm.method_type(e, x, "jt_array_at", "js array at", fields=(e.p("elem", ty(e)),))
    x.append(
        e.impl_interface(
            e.v("jt_array_at"),
            asp_iface(e, "function"),
            e.p(
                "call",
                body(
                    e,
                    e.let("v", cv_of(e, cve_code(e, a(e, "function")), cve_value(e, tm.recv_of(e)))),
                    e.let("i", _to(e, _unit_t(e, "jt_number"), a(e, "argument"))),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                _code_of(e, _seq_insts(e, e.v("v"), e.v("i"))),
                                _jval(
                                    e,
                                    in_(e, "elem"),
                                    _cat(e, _jv_expr(e, e.v("v")), "[", _jv_expr(e, e.v("i")), "]"),
                                    False,
                                    True,
                                ),
                            ),
                        )
                    ),
                ),
            ),
            e.p("exception_type", e.option_type_lowered_none()),
        )
    )


def _array_type(e, x):
    """`js.array{elem}`: a js Array of `elem`. `a.length` (a number), `a[i]` (an element, a place), `a.push(v)`,
    `a.pop()` (the last element, which an empty array has not: the caller's to know), and `a.iter()`, a `js.cursor` over
    it (so `foreach` works); a tuple of elements converts to an array literal."""
    elem = in_(e, "elem")
    _js_type(
        e,
        x,
        "jt_array",
        e.cat(e.s("array("), ty_desc(e, elem), e.s(")")),
        "jarray_m",
        [asp_id(e, "field"), op_id(e, "eq"), op_id(e, "ne")],
        body(
            e,
            e.if_only(is_equal(e, xx(e), outer(e), src_type(e)), ret_m(e, e.not_(dfalse(e)))),
            e.let("tk", tm.tuple_types(e, xx(e), src_type(e))),
            e.if_only(e.not_(e.fld(e.v("tk"), "is_some")), ret_m(e, dfalse(e))),
            e.foreach(
                e.fld(e.v("tk"), "value"),
                "et",
                e.if_only(
                    e.not_(type_can_cast_from(e, xx(e), loc(e), elem, e.v("et"))),
                    ret_m(e, dfalse(e)),
                ),
            ),
            e.ret(e.not_(dfalse(e))),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            *_tuple_elems(e, a(e, "cv"), "an array literal"),
            e.let("out", _insts_new(e)),
            _append_code(e, e.v("out"), cve_code(e, a(e, "cv"))),
            e.let("parts", e.list_new(str_(e))),
            # every element is converted before any failure leaves: the errors of all of them together
            *tm.parts_each(
                e,
                tm.fail_ret(e),
                "acf",
                lambda part: e.foreach(
                    e.v("elems"),
                    "ec",
                    part.block(
                        e.let("ev", tm.unwrap_or(e, cast_value(e, xx(e), loc(e), elem, e.v("ec")), part.fail)),
                        _append_code(e, e.v("out"), cve_code(e, e.v("ev"))),
                        push(e, e.v("parts"), _jv_expr(e, e.v("ev"))),
                    ),
                ),
            ),
            e.ret(
                ok_cve(
                    e,
                    cv_of(
                        e,
                        _code_of(e, e.v("out")),
                        _jval(e, outer(e), _cat(e, "[", e.join(e.v("parts"), ", "), "]")),
                    ),
                )
            ),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "jarray_m"),
                    is_equal(e, xx(e), elem, acc(e, xx(e), a(e, "other"), "jarray_m", "elem")),
                )
            ),
        ),
        e.dstr("object"),
        [("elem", elem)],
    )
    _eq_impls(e, x, "jt_array")
    _field_impl(
        e,
        x,
        "jt_array",
        body(
            e,
            _recv_res(e),
            # `a.at(i)`: element `i` (a place); `i` a number, run-time or constant
            e.if_only(
                tm.key_eq(e, a(e, "key"), "at"),
                _ret_v(
                    e,
                    ok_cve(
                        e,
                        cv_of(
                            e,
                            cve_code(e, e.v("v")),
                            e.call(
                                e.eval_builtin("value_empty"),
                                mk(
                                    e,
                                    "jt_array_at",
                                    e.p("elem", elem),
                                    e.p("recv", cv_of(e, code_none(e, loc(e)), cve_value(e, e.v("v")))),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                tm.key_eq(e, a(e, "key"), "length"),
                _ret_v(
                    e,
                    ok_cve(
                        e,
                        cv_of(
                            e,
                            cve_code(e, e.v("v")),
                            _jval(
                                e,
                                _unit_t(e, "jt_number"),
                                _cat(e, _jv_expr(e, e.v("v")), ".length"),
                                False,
                                True,
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                tm.key_eq(e, a(e, "key"), "push"),
                _ret_v(
                    e,
                    ok_cve(
                        e,
                        _method_value(
                            e,
                            e.v("v"),
                            _form_dot(e, e.s("push")),
                            mk(
                                e,
                                "jt_fn",
                                e.p("params", e.list_new(ty(e), elem)),
                                e.p("ret", _unit_t(e, "jt_number")),
                                e.p("throws", e.opt_none(ty(e))),
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                tm.key_eq(e, a(e, "key"), "pop"),
                _ret_v(
                    e,
                    ok_cve(
                        e,
                        _method_value(
                            e,
                            e.v("v"),
                            _form_dot(e, e.s("pop")),
                            mk(
                                e,
                                "jt_fn",
                                e.p("params", e.list_new(ty(e))),
                                e.p("ret", elem),
                                e.p("throws", e.opt_none(ty(e))),
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                tm.key_eq(e, a(e, "key"), "iter"),
                _ret_v(
                    e,
                    ok_cve(
                        e,
                        _method_value(
                            e,
                            e.v("v"),
                            _form_wrap(e, e.s("(a => ({a: a, i: 0}))")),
                            _fn_sig(e, [], mk(e, "jt_cursor", e.p("elem", elem))),
                        ),
                    ),
                ),
            ),
            _key_miss(e, e.cat(e.s("js: an array has no field "), tm.key_str(e, a(e, "key")))),
        ),
    )


def _fn_sig(e, params, ret):
    """A `jt_fn` signature with the parameter types `params`, returning `ret`, throwing nothing."""
    return mk(
        e,
        "jt_fn",
        e.p("params", e.list_new(ty(e), *params)),
        e.p("ret", ret),
        e.p("throws", e.opt_none(ty(e))),
    )


def _cursor_type(e, x):
    """`js.cursor{elem}`: a cursor over a js array, `{a, i}` (the array and the count of elements stepped past),
    the iterator protocol's `step()` (advances; whether an element was reached) and `get()` (the element reached)."""
    elem = in_(e, "elem")
    _js_type(
        e,
        x,
        "jt_cursor",
        e.cat(e.s("cursor("), ty_desc(e, elem), e.s(")")),
        "jcursor_m",
        [asp_id(e, "field")],
        body(e, e.ret(is_equal(e, xx(e), outer(e), src_type(e)))),
        body(e, e.ret(ok_cve(e, a(e, "cv")))),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "jcursor_m"),
                    is_equal(e, xx(e), elem, acc(e, xx(e), a(e, "other"), "jcursor_m", "elem")),
                )
            ),
        ),
        e.dstr("object"),
        [("elem", elem)],
    )
    _field_impl(
        e,
        x,
        "jt_cursor",
        body(
            e,
            _recv_res(e),
            e.if_only(
                tm.key_eq(e, a(e, "key"), "step"),
                _ret_v(
                    e,
                    ok_cve(
                        e,
                        _method_value(
                            e,
                            e.v("v"),
                            _form_wrap(e, e.s("(c => c.i < c.a.length ? (c.i++, true) : false)")),
                            _fn_sig(e, [], _bool_t(e)),
                        ),
                    ),
                ),
            ),
            e.if_only(
                tm.key_eq(e, a(e, "key"), "get"),
                _ret_v(
                    e,
                    ok_cve(
                        e,
                        _method_value(
                            e,
                            e.v("v"),
                            _form_wrap(e, e.s("(c => c.a[c.i - 1])")),
                            _fn_sig(e, [], elem),
                        ),
                    ),
                ),
            ),
            _key_miss(e, e.cat(e.s("js: a cursor has no field "), tm.key_str(e, a(e, "key")))),
        ),
    )


def _seq_insts(e, *cvs):
    """The statements of the code values `cvs`, in order."""
    return e.seq(
        e.let("__o", _insts_new(e)),
        *[_append_code(e, e.v("__o"), cve_code(e, cv)) for cv in cvs],
        e.ret(e.v("__o")),
    )


def _method_type(e, x):
    """`jt_method{name, sig}`: the method `name` of a receiver, a value whose expression is the receiver's; calling it
    is `recv.name(args)` (so `this` is the receiver), and binding it binds the receiver.
    """
    _js_type(
        e,
        x,
        "jt_method",
        e.match_of(
            in_(e, "form"),
            "fm",
            None,
            e.p("dot", e.cat(e.s("method "), e.fld(e.v("fm"), "name"))),
            e.p("wrap", e.cat(e.s("conversion "), e.fld(e.v("fm"), "js"))),
        ),
        "jmethod_m",
        [asp_id(e, "function")],
        body(e, e.ret(is_equal(e, xx(e), outer(e), src_type(e)))),
        body(e, e.ret(ok_cve(e, a(e, "cv")))),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "jmethod_m"),
                    and_b(
                        e,
                        _form_eq(
                            e,
                            in_(e, "form"),
                            acc(e, xx(e), a(e, "other"), "jmethod_m", "form"),
                        ),
                        is_equal(
                            e,
                            xx(e),
                            in_(e, "sig"),
                            acc(e, xx(e), a(e, "other"), "jmethod_m", "sig"),
                        ),
                    ),
                )
            ),
        ),
        e.dstr("method"),
        [("form", in_(e, "form")), ("sig", in_(e, "sig"))],
    )
    sig = in_(e, "sig")
    call = e.match_of(
        in_(e, "form"),
        "fm",
        None,
        e.p(
            "dot",
            _cat(
                e,
                _jv_expr(e, e.v("f")),
                ".",
                e.fld(e.v("fm"), "name"),
                "(",
                e.join(e.fld(e.v("args"), "exprs"), ", "),
                ")",
            ),
        ),
        e.p("wrap", _cat(e, e.fld(e.v("fm"), "js"), "(", _jv_expr(e, e.v("f")), ")")),
    )
    x.append(
        e.impl_interface(
            e.v("jt_method"),
            asp_iface(e, "function"),
            e.p(
                "call",
                body(
                    e,
                    *deferred_m(
                        e,
                        cve_t(e),
                        ("f", cast_value(e, xx(e), loc(e), outer(e), a(e, "function"))),
                        ("args", _args_of(e, acc(e, xx(e), sig, "jfn_m", "params"))),
                    ),
                    e.let("ret", acc(e, xx(e), sig, "jfn_m", "ret")),
                    e.let("out", _insts_new(e)),
                    _append_code(e, e.v("out"), cve_code(e, e.v("f"))),
                    _append_code(e, e.v("out"), e.fld(e.v("args"), "code")),
                    e.if_only(
                        has(e, xx(e), e.v("ret"), "jvoid_m"),
                        e.seq(
                            push(e, e.v("out"), _inst(e, _cat(e, call, ";"), loc(e))),
                            ret_m(e, ok_cve(e, cv_no(e, _code_of(e, e.v("out"))))),
                        ),
                    ),
                    e.let("r", _fresh(e, _xmod(e))),
                    push(
                        e,
                        e.v("out"),
                        _inst(e, _cat(e, "var ", e.v("r"), " = ", call, ";"), loc(e)),
                    ),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                _code_of(e, e.v("out")),
                                _jval(e, e.v("ret"), e.v("r"), True),
                            ),
                        )
                    ),
                ),
            ),
            e.p("exception_type", acc(e, xx(e), in_(e, "sig"), "jfn_m", "throws")),
        )
    )


def _count(e, list_):
    return e.seq(count_let(e, "__c"), count_loop(e, "__c", list_), e.ret(e.fld(e.v("__c"), "v")))


def _object_type(e, x):
    """`js.object{name}`: a declared js object type (nominal: its identity is its name), its members attached by
    `js.members{object, fields, methods}` (so declarations can refer to each other). `o.f` reads a field (a place),
    `o.m(args)` calls a method with `o` as `this`; a record with exactly the declared fields converts to an object
    literal."""
    fields = in_(e, "fields")
    _js_type(
        e,
        x,
        "jt_obj",
        in_(e, "name"),
        "jobj_m",
        [asp_id(e, "field"), op_id(e, "eq"), op_id(e, "ne")],
        body(
            e,
            e.if_only(is_equal(e, xx(e), outer(e), src_type(e)), ret_m(e, e.not_(dfalse(e)))),
            e.let("rk", lookup(e, xx(e), src_type(e), asp_iface(e, "record"))),
            e.if_only(e.not_(e.fld(e.v("rk"), "is_some")), ret_m(e, dfalse(e))),
            e.let("rn", e.rec(e.p("v", e.int_of(0)))),
            e.foreach(
                bim0(e, asp_iface(e, "record"), "field_types", e.fld(e.v("rk"), "value")),
                "en",
                e.seq(
                    e.incr(e.fld(e.v("rn"), "v")),
                    e.if_only(
                        e.not_(
                            e.fld(
                                tm.member_find(
                                    e, fields, _member_t(e), lambda m: _member_key(e, m), e.fld(e.v("en"), "key")
                                ),
                                "is_some",
                            )
                        ),
                        ret_m(e, dfalse(e)),
                    ),
                ),
            ),
            e.ret(e.eq(e.fld(e.v("rn"), "v"), _count(e, fields))),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.let("rk", lookup(e, xx(e), cve_type(e, a(e, "cv")), asp_iface(e, "record"))),
            e.let(
                "rf",
                bim(
                    e,
                    asp_iface(e, "record"),
                    "take_fields",
                    e.fld(e.v("rk"), "value"),
                    e.rec(
                        e.p("xx", xx(e)),
                        e.p("loc", loc(e)),
                        e.p("value", cve_value(e, a(e, "cv"))),
                    ),
                ),
            ),
            e.let("out", _insts_new(e)),
            _append_code(e, e.v("out"), cve_code(e, a(e, "cv"))),
            e.let("parts", e.list_new(str_(e))),
            # every field is converted before any failure leaves: the errors of all of them together
            *tm.parts_each(
                e,
                tm.fail_ret(e),
                "ocf",
                lambda part: e.foreach(
                    fields,
                    "fd",
                    part.block(
                        e.let(
                            "fv",
                            tm.unwrap_or(
                                e,
                                cast_value(
                                    e,
                                    xx(e),
                                    loc(e),
                                    e.fld(e.v("fd"), "ty"),
                                    tm.unwrap_or(e, e.call_m(e.v("rf"), "get", _member_key(e, e.v("fd"))), part.fail),
                                ),
                                part.fail,
                            ),
                        ),
                        _append_code(e, e.v("out"), cve_code(e, e.v("fv"))),
                        push(
                            e,
                            e.v("parts"),
                            _cat(e, e.fld(e.v("fd"), "name"), ": ", _jv_expr(e, e.v("fv"))),
                        ),
                    ),
                ),
            ),
            e.ret(
                ok_cve(
                    e,
                    cv_of(
                        e,
                        _code_of(e, e.v("out")),
                        _jval(e, outer(e), _cat(e, "{", e.join(e.v("parts"), ", "), "}")),
                    ),
                )
            ),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "jobj_m"),
                    e.eq(acc(e, xx(e), a(e, "other"), "jobj_m", "id"), in_(e, "id")),
                )
            ),
        ),
        e.dstr("object"),
        [("id", in_(e, "id")), ("name", in_(e, "name"))],
        e.opt_some(
            e.eval_builtin("artifact_exporter"),
            e.mb.as_(mk_arg(e, "jobj_exporter", e.tup()), e.eval_builtin("artifact_exporter")),
        ),
    )
    _eq_impls(e, x, "jt_obj")
    _field_impl(
        e,
        x,
        "jt_obj",
        body(
            e,
            _recv_res(e),
            # an indexed object's `o.at(i)`: element `i` (a place), as an array's
            e.foreach(
                in_(e, "index"),
                "xm",
                e.if_only(
                    tm.key_eq(e, a(e, "key"), "at"),
                    _ret_v(
                        e,
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                cve_code(e, e.v("v")),
                                e.call(
                                    e.eval_builtin("value_empty"),
                                    mk(
                                        e,
                                        "jt_array_at",
                                        e.p("elem", e.fld(e.v("xm"), "ty")),
                                        e.p("recv", cv_of(e, code_none(e, loc(e)), cve_value(e, e.v("v")))),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.foreach(
                fields,
                "fm",
                e.if_only(
                    e.eq(_member_key(e, e.v("fm")), a(e, "key")),
                    _ret_v(
                        e,
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                cve_code(e, e.v("v")),
                                _jval(
                                    e,
                                    e.fld(e.v("fm"), "ty"),
                                    _cat(e, _jv_expr(e, e.v("v")), ".", e.fld(e.v("fm"), "name")),
                                    False,
                                    True,
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.foreach(
                in_(e, "methods"),
                "mm",
                e.if_only(
                    e.eq(_member_key(e, e.v("mm")), a(e, "key")),
                    _ret_v(
                        e,
                        ok_cve(
                            e,
                            _method_value(e, e.v("v"), _form_dot(e, e.fld(e.v("mm"), "name")), e.fld(e.v("mm"), "ty")),
                        ),
                    ),
                ),
            ),
            _key_miss(e, e.cat(e.s("js: "), in_(e, "name"), e.s(" has no member "), tm.key_str(e, a(e, "key")))),
        ),
    )
    accessor(e, x, "jt_obj", "id", tm.unique_t(e))
    accessor(e, x, "jt_obj", "name", str_(e))
    accessor(e, x, "jt_obj", "fields", _members_t(e))
    accessor(e, x, "jt_obj", "methods", _members_t(e))
    accessor(e, x, "jt_obj", "index", _members_t(e))
    accessor(e, x, "jt_obj", "artifact_id", _artifact_id_opt_t(e))
    x.append(
        e.method_impl(
            e.v("jt_obj"),
            "set_artifact_id",
            e.mb.builtin("types", "artifact_id_source"),
            e.option_type_none(),
            e.stage(
                e.mb.set(
                    in_(e, "artifact_id"),
                    e.opt_some(e.mb.builtin("types", "artifact_id_source"), e.v("arg")),
                )
            ),
        )
    )
    _obj_exporter(e, x)
    for kind in ["fields", "methods", "index"]:
        x.append(
            e.method_impl(
                e.v("jt_obj"),
                "add_" + kind,
                _member_t(e),
                e.option_type_none(),
                e.stage(push(e, in_(e, kind), e.v("arg"))),
            )
        )


# The js runtime tags a union tells its members by, and each one's test (`%` is the value's expression).
UNION_TESTS = {
    "number": 'typeof % === "number"',
    "bigint": 'typeof % === "bigint"',
    "boolean": 'typeof % === "boolean"',
    "string": 'typeof % === "string"',
    "function": 'typeof % === "function"',
    "null": "% === null",
    "undefined": "% === undefined",
    "object": 'typeof % === "object" && % !== null',
}


def _union_test(e, tag, x_):
    """The js test that a union value (the expression `x_`) holds the member of runtime tag `tag`."""
    out = None
    for t_, text in reversed(list(UNION_TESTS.items())):
        parts = text.split("%")
        expr = [parts[0]]
        for rest in parts[1:]:
            expr.append(x_)
            expr.append(rest)
        piece = _cat(e, "(", *expr, ")")
        out = piece if out is None else e.if_else(e.eq(tag, e.s(t_)), piece, out)
    return out


def _variants_equal(e, marker, variants, pre=()):
    """`is_equal` of a union type (`marker` its kind's marker): the other is of the kind, with the same variants (names
    and types) in the same order; `pre`: statements deciding first (a declared union's identity)."""
    return body(
        e,
        e.if_only(e.not_(has(e, xx(e), a(e, "other"), marker)), ret_m(e, dfalse(e))),
        *pre,
        e.let("ov", acc(e, xx(e), a(e, "other"), marker, "variants")),
        e.if_only(
            e.not_(e.eq(_count(e, variants), _count(e, e.v("ov")))),
            ret_m(e, dfalse(e)),
        ),
        e.let("i", e.rec(e.p("v", e.int_of(0)))),
        e.foreach(
            variants,
            "vr",
            e.seq(
                e.let("o0", e.call_m(e.v("ov"), "get", e.fld(e.v("i"), "v"))),
                e.if_only(
                    or_b(
                        e,
                        e.not_(e.eq(e.fld(e.v("vr"), "key"), e.fld(e.v("o0"), "key"))),
                        e.not_(
                            is_equal(
                                e,
                                xx(e),
                                e.fld(e.v("vr"), "ty"),
                                e.fld(e.v("o0"), "ty"),
                            )
                        ),
                    ),
                    ret_m(e, dfalse(e)),
                ),
                e.incr(e.fld(e.v("i"), "v")),
            ),
        ),
        e.ret(e.not_(dfalse(e))),
    )


def _union_aspect(e, x, obj, variants, test, extract):
    """`eval.aspect_union` of the union type `obj` over its `variants` (`{key, ty}`): `test(vr, i, b)` is the js
    test that the value (the expression `b`) holds the variant `vr` (at index `i`), `extract(vr, b)` the expression
    reading its value.
    """
    picked = [
        e.let("b", _to(e, outer(e), a(e, "base"))),
        e.let("vr", e.call_m(variants, "get", a(e, "variant_index"))),
    ]
    x.append(
        e.impl_interface(
            e.v(obj),
            e.eval_builtin("aspect_union"),
            e.p(
                "variants",
                e.seq(
                    e.let(
                        "__vs",
                        e.list_new(e.mb.builtin("types", "aspect_union_variant")),
                    ),
                    e.foreach(
                        variants,
                        "__v",
                        push(
                            e,
                            e.v("__vs"),
                            e.call(
                                e.eval_builtin("aspect_union_variant"),
                                e.rec(
                                    e.p("key", e.fld(e.v("__v"), "key")),
                                    e.p("type", e.fld(e.v("__v"), "ty")),
                                ),
                            ),
                        ),
                    ),
                    e.ret(e.v("__vs")),
                ),
            ),
            e.p(
                "test",
                body(
                    e,
                    *picked,
                    e.ret(
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                cve_code(e, e.v("b")),
                                _jval(
                                    e,
                                    _bool_t(e),
                                    test(e.v("vr"), a(e, "variant_index"), _jv_expr(e, e.v("b"))),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            e.p(
                "extract",
                body(
                    e,
                    *picked,
                    e.ret(
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                cve_code(e, e.v("b")),
                                _jval(
                                    e,
                                    e.fld(e.v("vr"), "ty"),
                                    extract(e.v("vr"), _jv_expr(e, e.v("b"))),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _tagged_type(e, x):
    """`js.tagged{k: T, ...}`: a tagged union, a js object `{tag, value}`: `tag` the variant's index in canonical
    key order (a number: synthesized, like a field's name), `value` its payload (a variant without one takes
    `undefined`). Its variants are keyed by any constkeys. Its values are made by its constructors
    (`js.variant{ty, key}`); it converts only from itself; `match` compares the tag and reads `value`.
    `js.tagged_declare{name}` declares a named tagged union without variants (nominal: its identity is the
    declaration), `js.tagged_impl{ty, variants: {k: T, ...}}` gives it its variants once, so a union may contain
    itself (through an array, an option, a record or another union); its constructors are made after.
    """
    variants = in_(e, "variants")
    named = in_(e, "named")
    _js_type(
        e,
        x,
        "jt_tagged",
        e.seq(
            e.if_only(e.fld(named, "is_some"), e.ret(e.fld(named, "value"))),
            e.let("__ds", e.list_new(str_(e))),
            e.foreach(
                variants,
                "__v",
                push(
                    e,
                    e.v("__ds"),
                    e.cat(
                        tm.key_str(e, e.fld(e.v("__v"), "key")),
                        e.s(": "),
                        ty_desc(e, e.fld(e.v("__v"), "ty")),
                    ),
                ),
            ),
            e.ret(e.cat(e.s("tagged{"), e.join(e.v("__ds"), ", "), e.s("}"))),
        ),
        "jtagged_m",
        [e.eval_builtin("aspect_union_id")],
        can_cast_from_self(e),
        cast_from_self(e),
        _variants_equal(
            e,
            "jtagged_m",
            variants,
            [
                e.if_only(
                    or_b(e, e.fld(named, "is_some"), acc(e, xx(e), a(e, "other"), "jtagged_m", "nominal")),
                    ret_m(e, e.eq(in_(e, "id"), acc(e, xx(e), a(e, "other"), "jtagged_m", "id"))),
                )
            ],
        ),
        e.dstr("object"),
        [("variants", variants), ("id", in_(e, "id")), ("nominal", e.fld(named, "is_some"))],
    )
    accessor(e, x, "jt_tagged", "variants", _variants_t(e))
    x.append(
        e.method_impl(
            e.v("jt_tagged"),
            "set_variants",
            _variants_t(e),
            e.option_type_none(),
            e.stage(
                e.seq(
                    e.if_only(
                        in_(e, "impl"),
                        e.mb.panic(
                            e.cat(e.s("js: tagged union "), e.fld(named, "value"), e.s(" is implemented twice"))
                        ),
                    ),
                    e.mb.set(in_(e, "variants"), e.v("arg")),
                    e.mb.set(in_(e, "impl"), e.mb.as_(e.b(True), bool_t(e))),
                ),
            ),
        )
    )
    _union_aspect(
        e,
        x,
        "jt_tagged",
        variants,
        lambda vr, i, b_: _cat(e, "(", b_, ".tag === ", to_str(e, i), ")"),
        lambda vr, b_: _cat(e, b_, ".value"),
    )


def _tagged_new(e, named, impl, variants):
    """A tagged union type object (`jt_tagged`): `named` its declared name (none: a structural union), `impl` whether
    it has its variants."""
    return mk(
        e,
        "jt_tagged",
        e.p("id", tm.fresh_unique(e)),
        e.p("named", named),
        e.p("impl", impl),
        e.p("variants", variants),
    )


def _variant_type(e, x):
    """`jt_variant{ty, key, index, payload}`: the constructor of the variant `key` (at `index` in the union's
    variants; its payload type `payload`) of the tagged union `ty`, a callable type whose value is empty
    (`js.variant` yields its lowering wrapper): a call converts its argument to the payload and is the object literal
    `({tag: index, value: v})` (parenthesized: it may start a statement).
    """
    marker = "jvariant_m"
    _empty_callable(
        e,
        x,
        "jt_variant",
        marker,
        e.cat(e.s("js variant "), tm.key_str(e, in_(e, "key")), e.s(" of "), ty_desc(e, in_(e, "ty"))),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), marker),
                    and_b(
                        e,
                        e.eq(in_(e, "key"), acc(e, xx(e), a(e, "other"), marker, "key")),
                        is_equal(
                            e,
                            xx(e),
                            in_(e, "ty"),
                            acc(e, xx(e), a(e, "other"), marker, "ty"),
                        ),
                    ),
                )
            ),
        ),
        [("ty", in_(e, "ty")), ("key", in_(e, "key"))],
        body(
            e,
            e.let("v", _to(e, in_(e, "payload"), a(e, "argument"))),
            e.ret(
                ok_cve(
                    e,
                    cv_of(
                        e,
                        cve_code(e, e.v("v")),
                        _jval(
                            e,
                            in_(e, "ty"),
                            _cat(
                                e,
                                "({tag: ",
                                to_str(e, in_(e, "index")),
                                ", value: ",
                                _jv_expr(e, e.v("v")),
                                "})",
                            ),
                        ),
                    ),
                )
            ),
        ),
    )


def _empty_callable(e, x, obj, marker, desc, is_equal_, fields, call):
    """A callable type `obj` whose value is empty (a const function yields its lowering wrapper): identified by
    `marker` (implemented with `fields`, pairs of a marker method and its value), `call` its `function` aspect's
    call body."""
    self_type(
        e,
        x,
        obj,
        desc,
        e.aspect_dispatch(lv(e, marker + "_id"), asp_id(e, "function"), asp_id(e, "bind")),
        tm.no_cast_from(e),
        tm.cast_from_panic(e),
        no_cast_to(e),
        cast_to_panic(e),
        is_equal_,
    )
    x.append(e.impl_interface(e.v(obj), t(e, marker), *[e.p(k, v) for k, v in fields]))
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_bind(),
            e.p("bind", tm.bind_empty(e, "jebinding")),
        )
    )
    x.append(
        e.impl_interface(
            e.v(obj),
            asp_iface(e, "function"),
            e.p("call", call),
            e.p("exception_type", e.option_type_lowered_none()),
        )
    )


def _call_tail(e, call, ret):
    """The end of a call's body: the call expression `call` (its arguments' code already in `out`) as a statement
    when `ret` is `void`, else into a fresh `var`, the value of type `ret`."""
    return [
        e.if_only(
            has(e, xx(e), ret, "jvoid_m"),
            e.seq(
                push(e, e.v("out"), _inst(e, _cat(e, call, ";"), loc(e))),
                ret_m(e, ok_cve(e, cv_no(e, _code_of(e, e.v("out"))))),
            ),
        ),
        e.let("r", _fresh(e, _xmod(e))),
        push(
            e,
            e.v("out"),
            _inst(e, _cat(e, "var ", e.v("r"), " = ", call, ";"), loc(e)),
        ),
        e.ret(
            ok_cve(
                e,
                cv_of(e, _code_of(e, e.v("out")), _jval(e, ret, e.v("r"), True)),
            )
        ),
    ]


def _mref_type(e, x):
    """`jt_mref{object, name, sig}`: a reference to the method `name` (its function type `sig`) of the js object
    type `object` (`js.method_ref{object, name}`; an interface's method, `S.m`), called with the receiver first
    (`S.m((x, a, ...))`, the flat method-reference shape): the receiver converts to `object` (an implementation of
    it converts), the rest to the method's parameters, and the call is `x.m(a, ...)`."""
    sig = in_(e, "sig")
    marker = "jmref_m"
    _empty_callable(
        e,
        x,
        "jt_mref",
        marker,
        e.cat(
            e.s("js method reference "),
            ty_desc(e, in_(e, "object")),
            e.s("."),
            in_(e, "name"),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), marker),
                    and_b(
                        e,
                        e.eq(in_(e, "name"), acc(e, xx(e), a(e, "other"), marker, "name")),
                        is_equal(
                            e,
                            xx(e),
                            in_(e, "object"),
                            acc(e, xx(e), a(e, "other"), marker, "object"),
                        ),
                    ),
                )
            ),
        ),
        [("object", in_(e, "object")), ("name", in_(e, "name"))],
        body(
            e,
            *_tuple_elems(
                e,
                a(e, "argument"),
                "a method reference's argument (the receiver, then the arguments)",
            ),
            e.let("params", acc(e, xx(e), sig, "jfn_m", "params")),
            e.if_only(
                e.not_(
                    e.eq(
                        _count(e, e.v("elems")),
                        e.mb.operator_add(_count(e, e.v("params")), e.int_of(1)),
                    )
                ),
                ret_m(
                    e,
                    err_cve(
                        e,
                        loc(e),
                        e.cat(
                            e.s("js: "),
                            in_(e, "name"),
                            e.s(" takes the receiver and "),
                            to_str(e, _count(e, e.v("params"))),
                            e.s(" arguments"),
                        ),
                    ),
                ),
            ),
            # the receiver and every argument are converted before any failure leaves: their errors together
            e.let("out", _insts_new(e)),
            tm.gather_let(e, "__mrc"),
            e.let(
                "recv_o",
                e.mb.labeled(
                    "__mrl",
                    e.seq(
                        e.let(
                            "recv0",
                            tm.unwrap_or(
                                e,
                                cast_value(
                                    e, xx(e), loc(e), in_(e, "object"), e.call_m(e.v("elems"), "get", e.int_of(0))
                                ),
                                tm.fail_collect(e, "__mrc", e.mb.return_to("__mrl", e.opt_none(cve_t(e)))),
                            ),
                        ),
                        _append_code(e, e.v("out"), cve_code(e, e.v("recv0"))),
                        e.mb.return_to("__mrl", e.opt_some(cve_t(e), e.v("recv0"))),
                    ),
                ),
            ),
            e.let("exprs", e.list_new(str_(e))),
            _cell(e, "ai", e.int_of(1)),
            e.foreach(
                e.v("params"),
                "pt",
                e.seq(
                    e.mb.labeled(
                        "__mal",
                        e.seq(
                            e.let(
                                "av",
                                tm.unwrap_or(
                                    e,
                                    cast_value(
                                        e, xx(e), loc(e), e.v("pt"), e.call_m(e.v("elems"), "get", _cv(e, "ai"))
                                    ),
                                    tm.fail_collect(e, "__mrc", e.mb.return_label("__mal")),
                                ),
                            ),
                            _append_code(e, e.v("out"), cve_code(e, e.v("av"))),
                            push(e, e.v("exprs"), _jv_expr(e, e.v("av"))),
                        ),
                    ),
                    e.incr(e.fld(e.v("ai"), "v")),
                ),
            ),
            tm.fail_gathered(e, "__mrc", tm.fail_ret(e)),
            e.let("recv", e.fld(e.v("recv_o"), "value")),
            *_call_tail(
                e,
                _cat(
                    e,
                    _jv_expr(e, e.v("recv")),
                    ".",
                    in_(e, "name"),
                    "(",
                    e.join(e.v("exprs"), ", "),
                    ")",
                ),
                acc(e, xx(e), sig, "jfn_m", "ret"),
            ),
        ),
    )


def _impl_sig(e, inner, msig):
    """The function type implementing the method of type `msig` for an implementation over `inner`: the inner value,
    then the method's parameters, to the method's result (and exception)."""
    return e.seq(
        e.let("__ps", e.list_new(ty(e), inner)),
        e.foreach(
            acc(e, xx(e), msig, "jfn_m", "params"),
            "__p",
            push(e, e.v("__ps"), e.v("__p")),
        ),
        e.ret(
            e.mb.as_(
                mk(
                    e,
                    "jt_fn",
                    e.p("params", e.v("__ps")),
                    e.p("ret", acc(e, xx(e), msig, "jfn_m", "ret")),
                    e.p("throws", acc(e, xx(e), msig, "jfn_m", "throws")),
                ),
                ty(e),
            )
        ),
    )


def _impl_type(e, x):
    """`js.impl{name, object, inner, methods}`: an implementation of the js object type `object` (an interface:
    its declared methods) over a value of type `inner`, `methods` a `{params, body}` per method of `object`: the
    names of its arguments and its staged body, where `inner` and the arguments are bound. Each method is a function
    dependency over the inner value then the arguments (`<name>_<method>`, defined in a module on first use). A
    value is the object literal `({inner$: v, m(a0, ...) { return f(this.inner$, a0, ...); }, ...})` (so `x.m(...)`
    dispatches through the object), made by its constructor (`js.impl_new{ty}`, `A.new(v)`); it converts to
    `object` as is. Nominal: identified by its own id."""
    _js_type(
        e,
        x,
        "jt_impl",
        in_(e, "name"),
        "jimpl_m",
        [],
        can_cast_from_self(e),
        cast_from_self(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "jimpl_m"),
                    e.eq(acc(e, xx(e), a(e, "other"), "jimpl_m", "id"), in_(e, "id")),
                )
            ),
        ),
        e.dstr("object"),
        [
            ("id", in_(e, "id")),
            ("object", in_(e, "object")),
            ("inner", in_(e, "inner")),
            ("methods", in_(e, "methods")),
        ],
        cast_to=(
            body(e, e.ret(is_equal(e, xx(e), in_(e, "object"), a(e, "dest_type")))),
            body(
                e,
                e.let("v", _to(e, outer(e), a(e, "cv"))),
                e.ret(
                    ok_cve(
                        e,
                        cv_of(
                            e,
                            cve_code(e, e.v("v")),
                            _jval(e, in_(e, "object"), _jv_expr(e, e.v("v"))),
                        ),
                    )
                ),
            ),
        ),
    )


def _inew_type(e, x):
    """`jt_inew{ty}`: the constructor of the implementation `ty` (`js.impl_new{ty}`), a callable type whose value is
    empty: a call converts its argument to the inner type and is the implementation's object literal, each method
    delegating to its function (defined in the module on first use)."""
    impl = in_(e, "ty")

    def impl_acc(name):
        return acc(e, xx(e), impl, "jimpl_m", name)

    _empty_callable(
        e,
        x,
        "jt_inew",
        "jinew_m",
        e.cat(e.s("js constructor of "), ty_desc(e, impl)),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "jinew_m"),
                    is_equal(e, xx(e), impl, acc(e, xx(e), a(e, "other"), "jinew_m", "ty")),
                )
            ),
        ),
        [("ty", impl)],
        body(
            e,
            e.let("v", _to(e, impl_acc("inner"), a(e, "argument"))),
            e.let("out", _insts_new(e)),
            _append_code(e, e.v("out"), cve_code(e, e.v("v"))),
            e.let("parts", e.list_new(str_(e), _cat(e, "inner$: ", _jv_expr(e, e.v("v"))))),
            e.let(
                "om",
                e.call_m(reinterpret(e, impl_acc("object"), "jt_obj"), "methods", e.tup()),
            ),
            e.foreach(
                impl_acc("methods"),
                "im",
                e.seq(
                    e.let("msig", e.fld(_member_in(e, e.v("om"), _member_key(e, e.v("im"))), "ty")),
                    e.let(
                        "f",
                        _to(
                            e,
                            _impl_sig(e, impl_acc("inner"), e.v("msig")),
                            cv_of(
                                e,
                                code_none(e, loc(e)),
                                e.call(
                                    e.eval_builtin("value_empty"),
                                    e.fld(e.v("im"), "ty"),
                                ),
                            ),
                        ),
                    ),
                    _append_code(e, e.v("out"), cve_code(e, e.v("f"))),
                    e.let("pn", e.list_new(str_(e))),
                    e.foreach(
                        acc(e, xx(e), e.v("msig"), "jfn_m", "params"),
                        "__p",
                        push(e, e.v("pn"), _cat(e, "a", to_str(e, _count(e, e.v("pn"))))),
                    ),
                    e.let("fargs", e.list_new(str_(e), e.s("this.inner$"))),
                    e.foreach(e.v("pn"), "__n", push(e, e.v("fargs"), e.v("__n"))),
                    e.let(
                        "fcall",
                        _cat(
                            e,
                            _jv_expr(e, e.v("f")),
                            "(",
                            e.join(e.v("fargs"), ", "),
                            ")",
                        ),
                    ),
                    push(
                        e,
                        e.v("parts"),
                        _cat(
                            e,
                            e.fld(e.v("im"), "name"),
                            "(",
                            e.join(e.v("pn"), ", "),
                            ") { ",
                            e.if_else(
                                has(
                                    e,
                                    xx(e),
                                    acc(e, xx(e), e.v("msig"), "jfn_m", "ret"),
                                    "jvoid_m",
                                ),
                                e.dstr(""),
                                e.dstr("return "),
                            ),
                            e.v("fcall"),
                            "; }",
                        ),
                    ),
                ),
            ),
            e.ret(
                ok_cve(
                    e,
                    cv_of(
                        e,
                        _code_of(e, e.v("out")),
                        _jval(e, impl, _cat(e, "({", e.join(e.v("parts"), ", "), "})")),
                    ),
                )
            ),
        ),
    )


def _union_type(e, x):
    """`js.union{k: T, ...}`: an untagged js union, its members told apart by their runtime tags (one member per
    tag). A member's value converts to it as is (a value converts when exactly one member takes it); `match` tests
    the tag (`typeof`, `=== null`, ...) and reads the member."""
    variants = in_(e, "variants")
    _js_type(
        e,
        x,
        "jt_union",
        e.seq(
            e.let("__ds", e.list_new(str_(e))),
            e.foreach(
                variants,
                "__v",
                push(e, e.v("__ds"), ty_desc(e, e.fld(e.v("__v"), "ty"))),
            ),
            e.ret(e.join(e.v("__ds"), " | ")),
        ),
        "junion_m",
        [e.eval_builtin("aspect_union_id"), op_id(e, "eq"), op_id(e, "ne")],
        body(
            e,
            e.if_only(is_equal(e, xx(e), outer(e), src_type(e)), ret_m(e, e.not_(dfalse(e)))),
            e.let("n", e.rec(e.p("v", e.int_of(0)))),
            e.foreach(
                variants,
                "vr",
                e.if_only(
                    type_can_cast_from(e, xx(e), loc(e), e.fld(e.v("vr"), "ty"), src_type(e)),
                    e.incr(e.fld(e.v("n"), "v")),
                ),
            ),
            e.ret(e.eq(e.fld(e.v("n"), "v"), e.int_of(1))),
        ),
        body(
            e,
            e.let("st", cve_type(e, a(e, "cv"))),
            e.if_only(is_equal(e, xx(e), outer(e), e.v("st")), ret_m(e, ok_cve(e, a(e, "cv")))),
            e.foreach(
                variants,
                "vr",
                e.if_only(
                    type_can_cast_from(e, xx(e), loc(e), e.fld(e.v("vr"), "ty"), e.v("st")),
                    e.seq(
                        e.let("mv", _to(e, e.fld(e.v("vr"), "ty"), a(e, "cv"))),
                        ret_m(
                            e,
                            ok_cve(
                                e,
                                cv_of(
                                    e,
                                    cve_code(e, e.v("mv")),
                                    _jval(e, outer(e), _jv_expr(e, e.v("mv"))),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(err_cve(e, loc(e), "js: no member of the union takes this value")),
        ),
        _variants_equal(e, "junion_m", variants),
        e.dstr("union"),
        [("variants", variants)],
    )
    _eq_impls(e, x, "jt_union")

    _union_aspect(
        e,
        x,
        "jt_union",
        variants,
        lambda vr, i, b_: _union_test(e, _tag(e, xx(e), e.fld(vr, "ty")), b_),
        lambda vr, b_: b_,
    )


def _match_hook(e):
    """`match`: the base's code once, then `_arms_layout` over the cases' tags (each test a `bool`); the else arm is
    the fallback or, without one, the last case (the match is exhaustive, so it needs no test).
    """
    fb = a(e, "fallback")
    return _arms_layout(
        e,
        e.if_only(
            e.not_(cve_has(e, a(e, "base"))),
            ret_m(e, err_cve(e, loc(e), "js: match: the value has no value")),
        ),
        _append_code(e, e.v("out"), cve_code(e, a(e, "base"))),
        e.let("arms", e.list_new(e.rec(e.p("condition", cve_t(e)), e.p("body", cve_t(e))))),
        count_let(e, "ncase"),
        count_loop(e, "ncase", a(e, "cases")),
        e.let("elsm", e.map_new(str_(e), cve_t(e))),
        e.let("ci0", e.rec(e.p("v", e.int_of(0)))),
        e.foreach(
            a(e, "cases"),
            "cs",
            e.seq(
                e.incr(e.fld(e.v("ci0"), "v")),
                e.if_else(
                    and_b(
                        e,
                        e.not_(e.fld(fb, "is_some")),
                        e.eq(e.fld(e.v("ci0"), "v"), e.fld(e.v("ncase"), "v")),
                    ),
                    e.call_m(e.v("elsm"), "put", e.tup(e.s("else"), e.fld(e.v("cs"), "body"))),
                    push(
                        e,
                        e.v("arms"),
                        e.rec(
                            e.p("condition", e.fld(e.v("cs"), "test")),
                            e.p("body", e.fld(e.v("cs"), "body")),
                        ),
                    ),
                ),
            ),
        ),
        e.let(
            "els",
            e.if_else(
                e.fld(fb, "is_some"),
                fb,
                e.opt_some(cve_t(e), e.call_m(e.v("elsm"), "get", e.s("else"))),
            ),
        ),
    )


def _exit_var(e, key):
    """The variable carrying a block's result into its landing `key`: named after the landing's label."""
    return e.cat(_lbl(e, key), e.s("v"))


def _lbl(e, key, mod=None):
    """The label of a block's jump key (minted on first use) in `mod` (by default the target's module)."""
    return e.call_m(in_(e, "mod") if mod is None else mod, "label_of", key)


def _exc_transfer(e, out, next_opt, val, mod=None):
    """Appends to `out` the transfer of the exception `val` (an expression): to the landing `next_opt` (its exception
    variable `<label>x`, then `break`), or, with none, out of the function (`throw`)."""
    return e.if_else(
        e.fld(next_opt, "is_some"),
        e.seq(
            e.let("__nl", _lbl(e, e.fld(next_opt, "value"), mod)),
            push(e, out, _inst(e, _cat(e, "var ", e.v("__nl"), "x = ", val, ";"), loc(e))),
            push(e, out, _inst(e, _cat(e, "break ", e.v("__nl"), ";"), loc(e))),
        ),
        push(e, out, _inst(e, _cat(e, "throw ", val, ";"), loc(e))),
    )


def _exc_hooks(e):
    """The target's exception hooks. Every transfer the core makes is forward, to a landing later in the same or an
    enclosing region, so each is a `break` to the landing's labeled block (`h_resolve`), carrying the exception in
    the landing's variable `<label>x`. A guarded region is a js `try` whose `catch` makes that transfer (rethrowing a
    panic, `Panic$`: panics are not exceptions)."""
    opt_code_t = e.call(e.mb.types_option(), code_t(e))
    return [
        e.p(
            "jump",
            e.eresult_ok(
                code_t(e),
                _code_of(
                    e,
                    e.list_new(
                        lt(e, "jinst"),
                        _inst(e, _cat(e, "break ", _lbl(e, a(e, "dest")), ";"), loc(e)),
                    ),
                ),
            ),
        ),
        e.p(
            "guarded",
            body(
                e,
                e.let("ins", hf(e, "h_insts", a(e, "inner"))),
                count_let(e, "ni"),
                count_loop(e, "ni", e.v("ins")),
                e.if_only(
                    e.eq(e.fld(e.v("ni"), "v"), num(e, 0)),
                    ret_m(e, e.eresult_ok(code_t(e), a(e, "inner"))),
                ),
                e.let("d", _lbl(e, a(e, "dest"))),
                e.let("ce", _fresh(e, in_(e, "mod"))),
                e.let("out", _insts_new(e)),
                push(e, e.v("out"), _inst(e, e.s("try {"), loc(e))),
                _push_indented(e, e.v("ins"), e.dstr(""), "  "),
                push(
                    e,
                    e.v("out"),
                    _inst(e, _cat(e, "} catch (", e.v("ce"), ") {"), loc(e)),
                ),
                push(
                    e,
                    e.v("out"),
                    _inst(
                        e,
                        _cat(
                            e,
                            "  if (",
                            e.v("ce"),
                            " instanceof Panic$) throw ",
                            e.v("ce"),
                            ";",
                        ),
                        loc(e),
                    ),
                ),
                push(
                    e,
                    e.v("out"),
                    _inst(e, _cat(e, "  var ", e.v("d"), "x = ", e.v("ce"), ";"), loc(e)),
                ),
                push(e, e.v("out"), _inst(e, _cat(e, "  break ", e.v("d"), ";"), loc(e))),
                push(e, e.v("out"), _inst(e, e.s("}"), loc(e))),
                e.ret(e.eresult_ok(code_t(e), _code_of(e, e.v("out")))),
            ),
        ),
        # The landing of a call's exception: the callee's exception, converted to the caller's, moves on.
        e.p(
            "cast_exception",
            body(
                e,
                e.let("k", _lbl(e, a(e, "key"))),
                e.let("out", _insts_new(e)),
                push(e, e.v("out"), _label_inst(e, e.v("k"), loc(e))),
                e.let(
                    "v",
                    e.match_er(
                        cast_value(
                            e,
                            xx(e),
                            loc(e),
                            a(e, "caller_exc"),
                            cv_of(
                                e,
                                code_none(e, loc(e)),
                                _jval(e, a(e, "callee_exc"), _cat(e, e.v("k"), "x")),
                            ),
                        ),
                        "__r",
                        e.v("__r"),
                        ret_m(e, e.eresult_errs(opt_code_t, e.v("__r"))),
                    ),
                ),
                # A conversion without code only changes the static type (the js value is the same): no block, so
                # the core guards the call straight to `next`, or not at all when there is no `next`.
                e.if_only(
                    e.not_(is_target_code(e, cve_code(e, e.v("v")))),
                    ret_m(e, e.eresult_ok(opt_code_t, e.opt_none(code_t(e)))),
                ),
                _append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                _exc_transfer(e, e.v("out"), a(e, "next"), _jv_expr(e, e.v("v"))),
                e.ret(e.eresult_ok(opt_code_t, e.opt_some(code_t(e), _code_of(e, e.v("out"))))),
            ),
        ),
        # An unwinding cleanup: its landing, the drops, then on to the parent landing (or out of the function).
        e.p(
            "exc_cleanup",
            body(
                e,
                e.let("k", _lbl(e, a(e, "key"))),
                e.let("out", _insts_new(e)),
                push(e, e.v("out"), _label_inst(e, e.v("k"), loc(e))),
                _append_code(e, e.v("out"), a(e, "cleanup")),
                _exc_transfer(e, e.v("out"), a(e, "parent"), _cat(e, e.v("k"), "x")),
                e.ret(e.eresult_ok(code_t(e), _code_of(e, e.v("out")))),
            ),
        ),
        # A cleanup on a block exit's way out (a `finally`): a carried value moves on to the next landing's variable.
        e.p(
            "exit_trampoline",
            body(
                e,
                e.let("out", _insts_new(e)),
                push(e, e.v("out"), _label_inst(e, _lbl(e, a(e, "key")), loc(e))),
                _append_code(e, e.v("out"), a(e, "cleanup")),
                e.if_only(
                    e.fld(a(e, "argument"), "is_some"),
                    push(
                        e,
                        e.v("out"),
                        _inst(
                            e,
                            e.cat(
                                e.s("var "), _exit_var(e, a(e, "next")), e.s(" = "), _exit_var(e, a(e, "key")), e.s(";")
                            ),
                            loc(e),
                        ),
                    ),
                ),
                push(
                    e,
                    e.v("out"),
                    _inst(e, _cat(e, "break ", _lbl(e, a(e, "next")), ";"), loc(e)),
                ),
                e.ret(e.eresult_ok(code_t(e), _code_of(e, e.v("out")))),
            ),
        ),
        # a fresh variable: the binding is its own slot (the catch's `try_catch_finally` assigns the exception to it)
        e.p(
            "initial_bind",
            body(
                e,
                e.let("jb", mk(e, "jbinding", e.p("name", _fresh(e, in_(e, "mod"))), e.p("ty", a(e, "type")))),
                e.ret(
                    e.eresult_ok(
                        e.mb.types_initial_bind_result(),
                        e.call(
                            e.mb.eval_initial_bind_result(),
                            e.rec(e.p("binding", e.v("jb")), e.p("slot", e.v("jb"))),
                        ),
                    )
                ),
            ),
        ),
        e.p("try_catch_finally", _try_hook(e)),
    ]


def _try_hook(e):
    """`try`: the body, then the catch (the landing of the try's exceptions: its payload binding takes the landing's
    exception) and the join both arms fall to, then the finally code of the normal path. A valued try's result is a
    variable assigned in each arm, typed by the first valued one (`_arm_stmts`)."""
    catch_ = a(e, "catch")
    return body(
        e,
        e.let("mod", in_(e, "mod")),
        e.let("join", e.call_m(e.v("mod"), "label_fresh", e.tup())),
        tm.arms_state(e, e.p("res", _fresh(e, e.v("mod")))),
        e.let("bo", _insts_new(e)),
        e.let("b", a(e, "body")),
        # the body and the catch run before any failure leaves: their errors leave together
        tm.gather_let(e, "__trc"),
        e.mb.labeled("__tbl", _arm_stmts(e, "b", tm.fail_collect(e, "__trc", e.mb.return_label("__tbl")))),
        e.if_only(
            e.not_(cve_ended(e, a(e, "body"))),
            push(e, e.v("bo"), _inst(e, _cat(e, "break ", e.v("join"), ";"), loc(e))),
        ),
        e.if_only(
            e.fld(catch_, "is_some"),
            e.mb.labeled(
                "__tcl",
                e.seq(
                    e.let("cc", e.fld(catch_, "value")),
                    e.let("h", _lbl(e, e.fld(a(e, "catch_handler"), "value"))),
                    push(e, e.v("bo"), _label_inst(e, e.v("h"), loc(e))),
                    push(
                        e,
                        e.v("bo"),
                        _inst(
                            e,
                            _cat(
                                e,
                                "var ",
                                e.call_m(
                                    reinterpret(e, e.fld(e.v("cc"), "slot"), "jbinding"),
                                    "name",
                                    e.tup(),
                                ),
                                " = ",
                                e.v("h"),
                                "x;",
                            ),
                            loc(e),
                        ),
                    ),
                    e.let("cb", e.fld(e.v("cc"), "body")),
                    _arm_stmts(e, "cb", tm.fail_collect(e, "__trc", e.mb.return_label("__tcl"))),
                    e.if_only(
                        e.not_(cve_ended(e, e.v("cb"))),
                        push(
                            e,
                            e.v("bo"),
                            _inst(e, _cat(e, "break ", e.v("join"), ";"), loc(e)),
                        ),
                    ),
                ),
            ),
        ),
        tm.fail_gathered(e, "__trc", tm.fail_ret(e)),
        push(e, e.v("bo"), _label_inst(e, e.v("join"), loc(e))),
        e.if_only(
            e.fld(a(e, "finally_normal"), "is_some"),
            _append_code(e, e.v("bo"), e.fld(a(e, "finally_normal"), "value")),
        ),
        *tm.arms_finish(e, _code_of(e, e.v("bo")), "try"),
        e.let("all", _insts_new(e)),
        push(
            e,
            e.v("all"),
            _inst(e, _cat(e, "var ", e.fld(e.v("st"), "res"), ";"), loc(e)),
        ),
        e.foreach(e.v("bo"), "i0", push(e, e.v("all"), e.v("i0"))),
        e.ret(
            ok_cve(
                e,
                cv_of(
                    e,
                    _code_of(e, e.v("all")),
                    _jval(e, e.fld(e.v("st"), "ty", "value"), e.fld(e.v("st"), "res")),
                ),
            )
        ),
    )


def _raise_types(e, x):
    """`throw` and `panic`: callable types whose value is `()` cast to them. `throw(v)` raises `v`, converted to the
    enclosing function's exception type, along the core's exception destination (`eval.exc_dest`: the unwinding
    cleanups, then the catch or out of the function), as the dynamic target's `throw` does. `panic(message)` throws a
    `Panic$` error that no catch takes."""
    for obj, marker, desc in [
        ("jthrow", "jthrow_m", "js throw"),
        ("jpanic", "jpanic_m", "js panic"),
    ]:
        self_type(
            e,
            x,
            obj,
            e.s(desc),
            e.aspect_dispatch(lv(e, marker + "_id"), asp_id(e, "function"), asp_id(e, "bind")),
            tm.no_cast_from(e),
            tm.cast_from_panic(e),
            no_cast_to(e),
            cast_to_panic(e),
            body(e, e.ret(has(e, xx(e), a(e, "other"), marker))),
        )
        x.append(e.impl_interface(e.v(obj), t(e, marker)))
        x.append(
            e.impl_interface(
                e.v(obj),
                e.mb.eval_aspect_bind(),
                e.p("bind", tm.bind_empty(e, "jebinding")),
            )
        )
    exc = e.fld(xx(e), "current_exception_type")
    x.append(
        e.impl_interface(
            e.v("jthrow"),
            asp_iface(e, "function"),
            e.p(
                "call",
                body(
                    e,
                    # the thrown value (converted to the declared exception type) and the exception's destination
                    # are independent: both run first
                    *deferred_m(
                        e,
                        cve_t(e),
                        (
                            "v",
                            tm.as_er(
                                e,
                                e.mb.labeled(
                                    "__thv",
                                    e.seq(
                                        e.if_only(
                                            e.not_(e.fld(exc, "is_some")),
                                            tm.fail_err(
                                                e, loc(e), "js throw: the enclosing function declares no exception type"
                                            ),
                                        ),
                                        e.mb.return_to(
                                            "__thv",
                                            tm.must_ok(
                                                e, cast_value(e, xx(e), loc(e), e.fld(exc, "value"), a(e, "argument"))
                                            ),
                                        ),
                                    ),
                                ),
                                cve_t(e),
                            ),
                        ),
                        (
                            "dest",
                            e.call(
                                e.eval_builtin("exc_dest"),
                                e.rec(e.p("xx", xx(e)), e.p("loc", loc(e))),
                            ),
                        ),
                    ),
                    e.let("out", _insts_new(e)),
                    _append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                    _exc_transfer(e, e.v("out"), e.v("dest"), _jv_expr(e, e.v("v")), _xmod(e)),
                    e.ret(
                        ok_cve(
                            e,
                            e.call(
                                e.eval_builtin("codevalue_control_ended"),
                                _code_of(e, e.v("out")),
                            ),
                        )
                    ),
                ),
            ),
            e.p("exception_type", e.option_type_lowered_none()),
        )
    )
    x.append(
        e.impl_interface(
            e.v("jpanic"),
            asp_iface(e, "function"),
            e.p(
                "call",
                body(
                    e,
                    e.let("v", _to(e, _string_t(e), a(e, "argument"))),
                    e.let("out", _insts_new(e)),
                    _append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                    push(
                        e,
                        e.v("out"),
                        _inst(
                            e,
                            _cat(e, "throw new Panic$(", _jv_expr(e, e.v("v")), ");"),
                            loc(e),
                        ),
                    ),
                    e.ret(
                        ok_cve(
                            e,
                            e.call(
                                e.eval_builtin("codevalue_control_ended"),
                                _code_of(e, e.v("out")),
                            ),
                        )
                    ),
                ),
            ),
            e.p("exception_type", e.option_type_lowered_none()),
        )
    )


def _xmod_must(e, xx_):
    """The module of the target in the context `xx_` (always the js target in a js type's aspect)."""
    return e.call_m(
        e.call(e.mb.must_reinterpret(), e.tup(e.fld(xx_, "target"), lt(e, "jtarget"))),
        "mod",
        e.tup(),
    )


def _definition_name(e, fail=None):
    """In a definition's body: binds `name` to its constant string field `name`, else leaves by `fail` (the error
    result by default)."""
    fail = fail or tm.fail_ret(e)
    return [
        e.let("namecv", _jgfn_staged(e, graft(e, _jgfn_field(e, "name", fail)), fail)),
        e.if_only(
            e.not_(
                has_b(
                    e,
                    xx(e),
                    cve_type(e, e.v("namecv")),
                    e.mb.eval_aspect_string_const(),
                )
            ),
            fail("js definition name must be constant"),
        ),
        e.let("name", _const_str(e, e.v("namecv"))),
    ]


def _definition_object(e, label, fail):
    """In a definition's body: binds `ot` to its constant type field `object`, a js.object type, else leaves by
    `fail`."""
    return [
        e.let("ocv", _jgfn_field(e, "object", fail)),
        *tm.const_type_arg(e, label, e.v("ocv"), "ot", fail),
        e.if_only(
            e.not_(has(e, xx(e), e.v("ot"), "jobj_m")),
            fail(
                e.cat(
                    e.s(label + " object must be a js.object type, not "),
                    ty_desc(e, e.v("ot")),
                )
            ),
        ),
    ]


def _definition_oo(e):
    """Binds `oo` to the definition's object type `ot` (`_definition_object`) as its object."""
    return e.let("oo", reinterpret(e, e.v("ot"), "jt_obj"))


def _definition_wrapper(e, callable_):
    """A definition's result: the lowering wrapper over the callable type object `callable_`."""
    return ret_m(e, ok_cve(e, _jgfn_staged(e, e.lower(tm.lower_wrap(e, callable_)))))


def _definition_fn(e, x, kind):
    """`js.<kind>` for the kinds of TYPE_KINDS: a const function over its record of constants (`fn`/`ctor` take an
    optional `throws`), yielding the type (`members`: no value; `variant`, `method_ref`, `impl_new`: the callable, a
    lowering wrapper).
    """

    def is_(k):
        return e.mb.as_(e.b(kind == k), bool_t(e))

    want = {
        "fn": ["params", "ret"],
        "ctor": ["params", "ret"],
        "array": ["elem"],
        "record": ["fields"],
        "record_declare": ["name"],
        "record_impl": ["rec", "fields"],
        "tagged_declare": ["name"],
        "tagged_impl": ["ty", "variants"],
        "object": ["name"],
        "members": ["object", "fields", "methods"],
        "index": ["object", "elem"],
        "variant": ["ty", "key"],
        "method_ref": ["object", "name"],
        "impl": ["name", "object", "inner", "methods"],
        "impl_new": ["ty"],
    }
    rec_binds = [("keys", e.list_type(e.mb.types_constkey())), ("elems", e.list_type(ty(e)))]
    stmts = [
        e.let("argv", a(e, "argument")),
        e.if_only(
            e.not_(cve_has(e, e.v("argv"))),
            ret_m(e, err_cve(e, loc(e), "js definition argument has no value")),
        ),
        e.let("rk", lookup(e, xx(e), cve_type(e, e.v("argv")), asp_iface(e, "record"))),
        e.if_only(
            e.not_(e.fld(e.v("rk"), "is_some")),
            ret_m(e, err_cve(e, loc(e), "js definition argument must be a record")),
        ),
        e.let(
            "fields",
            bim(
                e,
                asp_iface(e, "record"),
                "take_fields",
                e.fld(e.v("rk"), "value"),
                e.rec(
                    e.p("xx", xx(e)),
                    e.p("loc", loc(e)),
                    e.p("value", cve_value(e, e.v("argv"))),
                ),
            ),
        ),
    ]
    if kind in ("union", "tagged"):
        stmts += [
            e.let("vs", e.list_new(_variant_t(e))),
            e.let("tags", e.list_new(str_(e))),
            # the variants in canonical key order (a tagged union's tags are their indices)
            e.let("vks", e.list_new(e.mb.types_constkey())),
            e.foreach(
                bim0(e, asp_iface(e, "record"), "field_types", e.fld(e.v("rk"), "value")),
                "en",
                push(e, e.v("vks"), e.fld(e.v("en"), "key")),
            ),
            # every variant is checked before any failure leaves: the errors of all of them together
            *tm.parts_each(
                e,
                tm.fail_ret(e),
                "uvp",
                lambda part: e.foreach(
                    e.call(e.eval_builtin("constkeys_canonical"), e.v("vks")),
                    "vk",
                    part.block(
                        e.let("vcv", _jgfn_field(e, e.v("vk"), part.fail)),
                        *tm.const_type_arg(e, "js " + kind, e.v("vcv"), "vt", part.fail),
                        e.if_only(
                            or_b(
                                e,
                                e.not_(has(e, xx(e), e.v("vt"), "jtype_m")),
                                (
                                    or_b(
                                        e,
                                        has(e, xx(e), e.v("vt"), "junion_m"),
                                        has(e, xx(e), e.v("vt"), "jmethod_m"),
                                    )
                                    if kind == "union"
                                    else has(e, xx(e), e.v("vt"), "jmethod_m")
                                ),
                            ),
                            part.fail(
                                e.cat(
                                    e.s("js " + kind + " members must be plain js types, not "),
                                    ty_desc(e, e.v("vt")),
                                )
                            ),
                        ),
                        *(
                            [
                                e.let("vtag", _tag(e, xx(e), e.v("vt"))),
                                e.foreach(
                                    e.v("tags"),
                                    "t0",
                                    e.if_only(
                                        e.eq(e.v("t0"), e.v("vtag")),
                                        part.fail(
                                            e.cat(
                                                e.s("js union members cannot be told apart: two have the runtime tag "),
                                                e.v("vtag"),
                                            )
                                        ),
                                    ),
                                ),
                                push(e, e.v("tags"), e.v("vtag")),
                            ]
                            if kind == "union"
                            else []
                        ),
                        push(
                            e,
                            e.v("vs"),
                            e.rec(e.p("key", e.v("vk")), e.p("ty", e.v("vt"))),
                        ),
                    ),
                ),
            ),
            e.let(
                "ut",
                (
                    mk(e, "jt_union", e.p("variants", e.v("vs")))
                    if kind == "union"
                    else _tagged_new(e, e.opt_none(str_(e)), e.not_(dfalse(e)), e.v("vs"))
                ),
            ),
            ret_m(e, ok_cve(e, _jgfn_staged(e, e.lower(e.mb.as_(e.v("ut"), ty(e)))))),
        ]
    else:
        stmts += [
            # `fn` and `ctor` take an optional `throws`.
            e.let("hast", e.rec(e.p("v", dfalse(e)))),
            e.foreach(
                bim0(e, asp_iface(e, "record"), "field_types", e.fld(e.v("rk"), "value")),
                "en0",
                e.if_only(
                    tm.key_eq(e, e.fld(e.v("en0"), "key"), "throws"),
                    e.mb.set(e.fld(e.v("hast"), "v"), e.b(True)),
                ),
            ),
            e.let(
                "want",
                e.if_else(
                    e.fld(e.v("hast"), "v"),
                    e.list_new(str_(e), *[e.s(w) for w in want[kind] + ["throws"]]),
                    e.list_new(str_(e), *[e.s(w) for w in want[kind]]),
                ),
            ),
            e.let("kc", e.rec(e.p("n", e.int_of(0)), e.p("bad", e.opt_none(str_(e))))),
            # every field name is checked, and the field set, before any failure leaves: their errors together
            tm.gather_let(e, "__kfc"),
            e.foreach(
                bim0(e, asp_iface(e, "record"), "field_types", e.fld(e.v("rk"), "value")),
                "en",
                e.seq(
                    e.incr(e.fld(e.v("kc"), "n")),
                    e.mb.labeled(
                        "__kfl",
                        e.seq(
                            e.let(
                                "ks",
                                tm.key_name(
                                    e,
                                    e.fld(e.v("en"), "key"),
                                    tm.fail_collect(e, "__kfc", e.mb.return_label("__kfl")),
                                    "js " + kind + ": field names must be strings",
                                ),
                            ),
                            e.let("hit", e.rec(e.p("v", dfalse(e)))),
                            e.foreach(
                                e.v("want"),
                                "w",
                                e.if_only(
                                    e.eq(e.v("w"), e.v("ks")),
                                    e.mb.set(e.fld(e.v("hit"), "v"), e.b(True)),
                                ),
                            ),
                            e.if_only(
                                e.not_(e.fld(e.v("hit"), "v")),
                                e.mb.set(e.fld(e.v("kc"), "bad"), e.opt_some(str_(e), e.v("ks"))),
                            ),
                        ),
                    ),
                ),
            ),
            count_let(e, "wn"),
            count_loop(e, "wn", e.v("want")),
            e.if_only(
                or_b(
                    e,
                    e.fld(e.fld(e.v("kc"), "bad"), "is_some"),
                    e.not_(e.eq(e.fld(e.v("kc"), "n"), e.fld(e.v("wn"), "v"))),
                ),
                tm.fail_collect(e, "__kfc", e.seq())(
                    e.cat(
                        e.s("js definition takes exactly the fields "),
                        e.join(e.v("want"), ", "),
                    )
                ),
            ),
            tm.fail_gathered(e, "__kfc", tm.fail_ret(e)),
        ]
        if kind in ("fn", "ctor"):
            stmts += [
                # the parameters (each of them), the result and the exception are checked before any failure
                # leaves: their errors together
                e.let("ptys", e.list_new(ty(e))),
                e.let("thrs", e.list_new(ty(e))),
                tm.gather_let(e, "__fnc"),
                _part_plain(
                    e,
                    "__fnc",
                    "__fnp",
                    lambda f: [
                        e.let("pcv", _jgfn_field(e, "params", f)),
                        e.let(
                            "ptk",
                            tm.tuple_parts(e, xx(e), loc(e), e.v("pcv")),
                        ),
                        e.if_only(
                            e.not_(e.fld(e.v("ptk"), "is_some")),
                            f("js fn/ctor params must be a tuple of types"),
                        ),
                        *tm.parts_each(
                            e,
                            f,
                            "fpp",
                            lambda part: e.foreach(
                                e.fld(e.v("ptk"), "value"),
                                "er",
                                part.block(
                                    e.let("ecv", tm.unwrap_or(e, e.v("er"), part.fail)),
                                    *tm.const_type_arg(e, "js fn/ctor", e.v("ecv"), "pt", part.fail),
                                    e.if_only(
                                        e.not_(has(e, xx(e), e.v("pt"), "jtype_m")),
                                        part.fail(
                                            e.cat(
                                                e.s("js fn/ctor parameters must be js types, not "),
                                                ty_desc(e, e.v("pt")),
                                            )
                                        ),
                                    ),
                                    push(e, e.v("ptys"), e.v("pt")),
                                ),
                            ),
                        ),
                    ],
                ),
                _part_bound(
                    e,
                    "__fnc",
                    "__fnr",
                    [("rt", ty(e))],
                    lambda f: [
                        e.let("rcv", _jgfn_field(e, "ret", f)),
                        *tm.const_type_arg(e, "js fn/ctor", e.v("rcv"), "rt", f),
                        e.if_only(
                            e.not_(
                                or_b(
                                    e,
                                    has(e, xx(e), e.v("rt"), "jtype_m"),
                                    and_b(e, is_("fn"), has(e, xx(e), e.v("rt"), "jvoid_m")),
                                )
                            ),
                            f(
                                e.cat(
                                    e.s("js fn/ctor ret must be a js type (or void for fn), not "),
                                    ty_desc(e, e.v("rt")),
                                )
                            ),
                        ),
                    ],
                ),
                e.if_only(
                    e.fld(e.v("hast"), "v"),
                    _part_plain(
                        e,
                        "__fnc",
                        "__fnt",
                        lambda f: [
                            e.let("tcv", _jgfn_field(e, "throws", f)),
                            *tm.const_type_arg(e, "js fn/ctor", e.v("tcv"), "tt", f),
                            e.if_only(
                                e.not_(has(e, xx(e), e.v("tt"), "jtype_m")),
                                f(
                                    e.cat(
                                        e.s("js fn/ctor throws must be a js type, not "),
                                        ty_desc(e, e.v("tt")),
                                    )
                                ),
                            ),
                            push(e, e.v("thrs"), e.v("tt")),
                        ],
                    ),
                ),
                tm.fail_gathered(e, "__fnc", tm.fail_ret(e)),
                *_part_read(e, "__fnr", [("rt", ty(e))]),
                e.let(
                    "thr",
                    e.if_else(
                        e.fld(e.v("hast"), "v"),
                        e.opt_some(ty(e), e.call_m(e.v("thrs"), "get", e.int_of(0))),
                        e.opt_none(ty(e)),
                    ),
                ),
                e.let(
                    "sig",
                    e.if_else(
                        is_("fn"),
                        e.mb.as_(
                            mk(
                                e,
                                "jt_fn",
                                e.p("params", e.v("ptys")),
                                e.p("ret", e.v("rt")),
                                e.p("throws", e.v("thr")),
                            ),
                            ty(e),
                        ),
                        e.mb.as_(
                            mk(
                                e,
                                "jt_ctor",
                                e.p("params", e.v("ptys")),
                                e.p("ret", e.v("rt")),
                                e.p("throws", e.v("thr")),
                            ),
                            ty(e),
                        ),
                    ),
                ),
                ret_m(e, ok_cve(e, _jgfn_staged(e, e.lower(e.v("sig"))))),
            ]
        elif kind == "array":
            stmts += [
                e.let("ecv", _jgfn_field(e, "elem")),
                *tm.const_type_arg(e, "js array", e.v("ecv"), "el"),
                e.if_only(
                    e.not_(has(e, xx(e), e.v("el"), "jtype_m")),
                    ret_m(
                        e,
                        err_cve(
                            e,
                            loc(e),
                            e.cat(
                                e.s("js array elem must be a js type, not "),
                                ty_desc(e, e.v("el")),
                            ),
                        ),
                    ),
                ),
                e.let("at", mk(e, "jt_array", e.p("elem", e.v("el")))),
                ret_m(e, ok_cve(e, _jgfn_staged(e, e.lower(e.mb.as_(e.v("at"), ty(e)))))),
            ]
        elif kind == "record":
            stmts += [
                *_rec_fields(e, "js record", "fields", tm.fail_ret(e)),
                e.let(
                    "rt",
                    mk(
                        e,
                        "jt_rec",
                        e.p("id", tm.fresh_unique(e)),
                        e.p("named", e.opt_none(str_(e))),
                        e.p("impl", e.not_(dfalse(e))),
                        e.p("keys", e.v("keys")),
                        e.p("elems", e.v("elems")),
                    ),
                ),
                ret_m(e, ok_cve(e, _jgfn_staged(e, e.lower(e.mb.as_(e.v("rt"), ty(e)))))),
            ]
        elif kind == "record_declare":
            stmts += [
                *_definition_name(e),
                e.let(
                    "rt",
                    mk(
                        e,
                        "jt_rec",
                        e.p("id", tm.fresh_unique(e)),
                        e.p("named", e.opt_some(str_(e), e.v("name"))),
                        e.p("impl", dfalse(e)),
                        e.p("keys", e.list_new(e.mb.types_constkey())),
                        e.p("elems", e.list_new(ty(e))),
                    ),
                ),
                ret_m(e, ok_cve(e, _jgfn_staged(e, e.lower(e.mb.as_(e.v("rt"), ty(e)))))),
            ]
        elif kind == "tagged_declare":
            stmts += [
                *_definition_name(e),
                e.let("tt", _tagged_new(e, e.opt_some(str_(e), e.v("name")), dfalse(e), e.list_new(_variant_t(e)))),
                ret_m(e, ok_cve(e, _jgfn_staged(e, e.lower(e.mb.as_(e.v("tt"), ty(e)))))),
            ]
        elif kind == "tagged_impl":
            stmts += [
                e.let("tcv", _jgfn_field(e, "ty")),
                *tm.const_type_arg(e, "js tagged_impl", e.v("tcv"), "tty"),
                e.if_only(
                    or_b(
                        e,
                        e.not_(has(e, xx(e), e.v("tty"), "jtagged_m")),
                        e.not_(acc(e, xx(e), e.v("tty"), "jtagged_m", "nominal")),
                    ),
                    ret_m(e, err_cve(e, loc(e), "js tagged_impl ty must be a js.tagged_declare type")),
                ),
                *_rec_fields(e, "js tagged_impl", "variants", tm.fail_ret(e)),
                e.let("vs", e.list_new(_variant_t(e))),
                tm.zip_lists(
                    e,
                    e.v("keys"),
                    e.v("elems"),
                    "vk",
                    "vt",
                    ty(e),
                    e.seq(
                        e.if_only(
                            has(e, xx(e), e.v("vt"), "jmethod_m"),
                            ret_m(
                                e,
                                err_cve(
                                    e,
                                    loc(e),
                                    e.cat(
                                        e.s("js tagged_impl members must be plain js types, not "),
                                        ty_desc(e, e.v("vt")),
                                    ),
                                ),
                            ),
                        ),
                        push(e, e.v("vs"), e.rec(e.p("key", e.v("vk")), e.p("ty", e.v("vt")))),
                    ),
                ),
                e.call_m(reinterpret(e, e.v("tty"), "jt_tagged"), "set_variants", e.v("vs")),
                ret_m(e, ok_cve(e, cv_no(e, code_none(e, loc(e))))),
            ]
        elif kind == "record_impl":
            stmts += [
                # the record and its fields are checked before any failure leaves: their errors together
                tm.gather_let(e, "__ric"),
                _part_bound(
                    e,
                    "__ric",
                    "__rir",
                    [("rty", ty(e))],
                    lambda f: [
                        e.let("rcv", _jgfn_field(e, "rec", f)),
                        *tm.const_type_arg(e, "js record_impl", e.v("rcv"), "rty", f),
                        e.if_only(
                            e.not_(has(e, xx(e), e.v("rty"), "jrec_m")),
                            f("js record_impl rec must be a js.record_declare type"),
                        ),
                    ],
                ),
                _part_bound(e, "__ric", "__rif", rec_binds, lambda f: _rec_fields(e, "js record_impl", "fields", f)),
                tm.fail_gathered(e, "__ric", tm.fail_ret(e)),
                *_part_read(e, "__rir", [("rty", ty(e))]),
                *_part_read(e, "__rif", rec_binds),
                e.call_m(
                    reinterpret(e, e.v("rty"), "jt_rec"),
                    "set_fields",
                    e.rec(e.p("keys", e.v("keys")), e.p("elems", e.v("elems"))),
                ),
                ret_m(e, ok_cve(e, cv_no(e, code_none(e, loc(e))))),
            ]
        elif kind == "members":
            # the object and every member of both groups are checked before any failure leaves: their errors
            # together; the members are attached once all of them are
            def group(kind, f):
                return [
                    e.let(kind + "_cv", _jgfn_field(e, kind, f)),
                    e.let(
                        kind + "_rk",
                        lookup(
                            e,
                            xx(e),
                            cve_type(e, e.v(kind + "_cv")),
                            asp_iface(e, "record"),
                        ),
                    ),
                    e.if_only(
                        e.not_(e.fld(e.v(kind + "_rk"), "is_some")),
                        f("js members " + kind + " must be a record of types"),
                    ),
                    e.let(
                        kind + "_f",
                        bim(
                            e,
                            asp_iface(e, "record"),
                            "take_fields",
                            e.fld(e.v(kind + "_rk"), "value"),
                            e.rec(
                                e.p("xx", xx(e)),
                                e.p("loc", loc(e)),
                                e.p("value", cve_value(e, e.v(kind + "_cv"))),
                            ),
                        ),
                    ),
                    *tm.parts_each(
                        e,
                        f,
                        kind + "_mp",
                        lambda part: e.foreach(
                            bim0(
                                e,
                                asp_iface(e, "record"),
                                "field_types",
                                e.fld(e.v(kind + "_rk"), "value"),
                            ),
                            "en",
                            part.block(
                                e.let(
                                    "mk",
                                    tm.key_name(
                                        e,
                                        e.fld(e.v("en"), "key"),
                                        part.fail,
                                        "js members: member names must be strings",
                                    ),
                                ),
                                e.let(
                                    "mcv",
                                    tm.unwrap_or(e, e.call_m(e.v(kind + "_f"), "get", e.v("mk")), part.fail),
                                ),
                                *tm.const_type_arg(e, "js members", e.v("mcv"), "mt", part.fail),
                                e.if_only(
                                    e.not_(
                                        has(
                                            e,
                                            xx(e),
                                            e.v("mt"),
                                            ("jfn_m" if kind == "methods" else "jtype_m"),
                                        )
                                    ),
                                    part.fail(
                                        e.cat(
                                            e.s(
                                                "js members "
                                                + kind
                                                + " must be "
                                                + ("function types" if kind == "methods" else "js types")
                                                + ", not "
                                            ),
                                            ty_desc(e, e.v("mt")),
                                        )
                                    ),
                                ),
                                push(
                                    e,
                                    e.v(kind + "_ms"),
                                    e.rec(
                                        e.p("key", e.fld(e.v("en"), "key")),
                                        e.p("name", e.v("mk")),
                                        e.p("ty", e.v("mt")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ]

            stmts += [
                tm.gather_let(e, "__mbc"),
                _part_bound(e, "__mbc", "__mbo", [("ot", ty(e))], lambda f: _definition_object(e, "js members", f)),
                *[e.let(kind + "_ms", e.list_new(_member_t(e))) for kind in ["fields", "methods"]],
                *[
                    _part_plain(e, "__mbc", "__mbg_" + kind, lambda f, kind=kind: group(kind, f))
                    for kind in ["fields", "methods"]
                ],
                tm.fail_gathered(e, "__mbc", tm.fail_ret(e)),
                *_part_read(e, "__mbo", [("ot", ty(e))]),
                _definition_oo(e),
                *[
                    e.foreach(e.v(kind + "_ms"), "mm0", e.call_m(e.v("oo"), "add_" + kind, e.v("mm0")))
                    for kind in ["fields", "methods"]
                ],
                ret_m(e, ok_cve(e, cv_no(e, code_none(e, loc(e))))),
            ]
        elif kind == "index":
            stmts += [
                # the object and the element type are checked before any failure leaves, then every conflict with
                # the object's members: their errors together
                tm.gather_let(e, "__ixc"),
                _part_bound(e, "__ixc", "__ixo", [("ot", ty(e))], lambda f: _definition_object(e, "js index", f)),
                _part_bound(
                    e,
                    "__ixc",
                    "__ixe",
                    [("et", ty(e))],
                    lambda f: [
                        e.let("ecv", _jgfn_field(e, "elem", f)),
                        *tm.const_type_arg(e, "js index", e.v("ecv"), "et", f),
                        e.if_only(
                            e.not_(has(e, xx(e), e.v("et"), "jtype_m")),
                            f(e.cat(e.s("js index elem must be a js type, not "), ty_desc(e, e.v("et")))),
                        ),
                    ],
                ),
                tm.fail_gathered(e, "__ixc", tm.fail_ret(e)),
                *_part_read(e, "__ixo", [("ot", ty(e))]),
                *_part_read(e, "__ixe", [("et", ty(e))]),
                _definition_oo(e),
                *[
                    e.foreach(
                        e.call_m(e.v("oo"), kind, e.tup()),
                        "xm",
                        e.if_only(
                            tm.key_eq(e, _member_key(e, e.v("xm")), "at"),
                            *tm.err_push(e, "__ixc", e.cat(e.s("js index: "), ty_desc(e, e.v("ot")), e.s(" " + what))),
                        ),
                    )
                    for kind, what in [
                        ("index", "is indexed already"),
                        ("methods", "has a method named at"),
                        ("fields", "has a field named at"),
                    ]
                ],
                tm.fail_gathered(e, "__ixc", tm.fail_ret(e)),
                e.call_m(
                    e.v("oo"),
                    "add_index",
                    e.rec(
                        e.p("key", e.mb.as_(e.s("at"), e.mb.types_constkey())),
                        e.p("name", e.s("at")),
                        e.p("ty", e.v("et")),
                    ),
                ),
                ret_m(e, ok_cve(e, cv_no(e, code_none(e, loc(e))))),
            ]
        elif kind == "method_ref":
            stmts += [
                # the name and the object are checked before any failure leaves: their errors together
                tm.gather_let(e, "__mrc"),
                _part_bound(e, "__mrc", "__mrn", [("name", str_(e))], lambda f: _definition_name(e, f)),
                _part_bound(e, "__mrc", "__mro", [("ot", ty(e))], lambda f: _definition_object(e, "js method_ref", f)),
                tm.fail_gathered(e, "__mrc", tm.fail_ret(e)),
                *_part_read(e, "__mrn", [("name", str_(e))]),
                *_part_read(e, "__mro", [("ot", ty(e))]),
                _definition_oo(e),
                e.let(
                    "ms",
                    tm.member_find(
                        e,
                        e.call_m(e.v("oo"), "methods", e.tup()),
                        _member_t(e),
                        lambda m: _member_key(e, m),
                        e.mb.as_(e.v("name"), e.mb.types_constkey()),
                    ),
                ),
                e.if_only(
                    e.not_(e.fld(e.v("ms"), "is_some")),
                    ret_m(
                        e,
                        err_cve(
                            e,
                            loc(e),
                            e.cat(
                                ty_desc(e, e.v("ot")),
                                e.s(" has no method "),
                                e.v("name"),
                            ),
                        ),
                    ),
                ),
                _definition_wrapper(
                    e,
                    mk(
                        e,
                        "jt_mref",
                        e.p("object", e.v("ot")),
                        e.p("name", e.v("name")),
                        e.p("sig", e.fld(e.v("ms"), "value", "m", "ty")),
                    ),
                ),
            ]
        elif kind == "impl":
            mfail = tm.fail_collect(e, "__imc", e.mb.return_label("__iml"))
            mm_spec = (
                "keyed",
                (
                    "rec",
                    [("params", ("tuple", "str", str_(e))), ("body", "expr")],
                ),
            )
            impl_parts = [
                ("__imn", [("name", str_(e))], lambda f: _definition_name(e, f)),
                ("__imo", [("ot", ty(e))], lambda f: _definition_object(e, "js impl", f)),
                (
                    "__imi",
                    [("it", ty(e))],
                    lambda f: [
                        e.let("icv", _jgfn_field(e, "inner", f)),
                        *tm.const_type_arg(e, "js impl", e.v("icv"), "it", f),
                        e.if_only(
                            e.not_(has(e, xx(e), e.v("it"), "jtype_m")),
                            f(
                                e.cat(
                                    e.s("js impl inner must be a js type, not "),
                                    ty_desc(e, e.v("it")),
                                )
                            ),
                        ),
                    ],
                ),
                (
                    "__imm",
                    [("mm", tm.spec_type(e, mm_spec))],
                    lambda f: tm.const_arg(e, "js impl", _jgfn_field(e, "methods", f), mm_spec, "mm", fail=f),
                ),
            ]
            stmts += [
                # the name, object, inner type and methods are checked before any failure leaves, then the methods
                # against the object's: each group's errors together
                tm.gather_let(e, "__imc"),
                *[_part_bound(e, "__imc", label, binds, stmts_) for label, binds, stmts_ in impl_parts],
                tm.fail_gathered(e, "__imc", tm.fail_ret(e)),
                *[st for label, binds, _ in impl_parts for st in _part_read(e, label, binds)],
                _definition_oo(e),
                e.let("om", e.call_m(e.v("oo"), "methods", e.tup())),
                e.if_only(
                    e.not_(e.eq(_count(e, e.v("mm")), _count(e, e.v("om")))),
                    tm.fail_collect(e, "__imc", e.seq())(
                        e.cat(
                            e.s("js impl methods must be exactly the methods of "),
                            ty_desc(e, e.v("ot")),
                        )
                    ),
                ),
                e.let("ims", e.list_new(_member_t(e))),
                e.foreach(
                    e.v("om"),
                    "sm",
                    e.mb.labeled(
                        "__iml",
                        e.seq(
                            e.if_only(
                                e.not_(e.call_m(e.v("mm"), "has", _member_key(e, e.v("sm")))),
                                mfail(
                                    e.cat(
                                        e.s("js impl misses the method "),
                                        e.fld(e.v("sm"), "name"),
                                    )
                                ),
                            ),
                            e.let("me", e.call_m(e.v("mm"), "get", _member_key(e, e.v("sm")))),
                            e.if_only(
                                e.not_(
                                    e.eq(
                                        _count(e, e.fld(e.v("me"), "params")),
                                        _count(
                                            e,
                                            acc(
                                                e,
                                                xx(e),
                                                e.fld(e.v("sm"), "ty"),
                                                "jfn_m",
                                                "params",
                                            ),
                                        ),
                                    )
                                ),
                                mfail(
                                    e.cat(
                                        e.s("js impl method "),
                                        e.fld(e.v("sm"), "name"),
                                        e.s(" names a parameter per argument of "),
                                        ty_desc(e, e.fld(e.v("sm"), "ty")),
                                    )
                                ),
                            ),
                            e.let("mps", e.list_new(str_(e), e.s("inner"))),
                            e.foreach(
                                e.fld(e.v("me"), "params"),
                                "__pn",
                                push(e, e.v("mps"), e.v("__pn")),
                            ),
                            e.let("mid", tm.fresh_unique(e)),
                            e.let("mname", e.cat(e.v("name"), e.s("_"), e.fld(e.v("sm"), "name"))),
                            e.let("mcell", tm.cell_new(e, "jcell", e.v("mid"), e.v("mname"))),
                            e.let("mty", _impl_sig(e, e.v("it"), e.fld(e.v("sm"), "ty"))),
                            e.let(
                                "md",
                                mk(
                                    e,
                                    "jfdep",
                                    e.p("id", e.v("mid")),
                                    e.p("name", e.v("mname")),
                                    e.p("params", e.v("mps")),
                                    e.p("ty", e.v("mty")),
                                    e.p("cell", e.v("mcell")),
                                ),
                            ),
                            # the method compiled now, into its cell (its errors are its first use's)
                            *tm.dep_compile(
                                e,
                                _DEP,
                                lambda f_: {
                                    "id": e.v("mid"),
                                    "name": e.v("mname"),
                                    "params": e.v("mps"),
                                    "ty": e.v("mty"),
                                    "body": e.fld(e.v("me"), "body"),
                                    "cell": e.v("mcell"),
                                }[f_],
                                lambda errs: e.seq(e.call_m(e.v("mcell"), "set_errs", errs), e.seq()),
                            ),
                            push(
                                e,
                                e.v("ims"),
                                e.rec(
                                    e.p("key", _member_key(e, e.v("sm"))),
                                    e.p("name", e.fld(e.v("sm"), "name")),
                                    e.p("ty", e.mb.as_(e.v("md"), ty(e))),
                                ),
                            ),
                        ),
                    ),
                ),
                tm.fail_gathered(e, "__imc", tm.fail_ret(e)),
                e.let(
                    "imt",
                    mk(
                        e,
                        "jt_impl",
                        e.p("id", tm.fresh_unique(e)),
                        e.p("name", e.v("name")),
                        e.p("object", e.v("ot")),
                        e.p("inner", e.v("it")),
                        e.p("methods", e.v("ims")),
                    ),
                ),
                ret_m(e, ok_cve(e, _jgfn_staged(e, e.lower(e.mb.as_(e.v("imt"), ty(e)))))),
            ]
        elif kind == "impl_new":
            stmts += [
                e.let("tcv", _jgfn_field(e, "ty")),
                *tm.const_type_arg(e, "js impl_new", e.v("tcv"), "tt"),
                e.if_only(
                    e.not_(has(e, xx(e), e.v("tt"), "jimpl_m")),
                    ret_m(
                        e,
                        err_cve(
                            e,
                            loc(e),
                            e.cat(
                                e.s("js impl_new ty must be a js.impl type, not "),
                                ty_desc(e, e.v("tt")),
                            ),
                        ),
                    ),
                ),
                _definition_wrapper(e, mk(e, "jt_inew", e.p("ty", e.v("tt")))),
            ]
        elif kind == "variant":
            stmts += [
                # the key and the type are checked before any failure leaves: their errors together
                tm.gather_let(e, "__vrc"),
                _part_bound(
                    e,
                    "__vrc",
                    "__vrk",
                    [("vkey", e.mb.types_constkey())],
                    lambda f: tm.const_arg(e, "js variant", _jgfn_field(e, "key", f), "key", "vkey", fail=f),
                ),
                _part_bound(
                    e,
                    "__vrc",
                    "__vrt",
                    [("tt", ty(e))],
                    lambda f: [
                        e.let("tcv", _jgfn_field(e, "ty", f)),
                        *tm.const_type_arg(e, "js variant", e.v("tcv"), "tt", f),
                        e.if_only(
                            e.not_(has(e, xx(e), e.v("tt"), "jtagged_m")),
                            f(
                                e.cat(
                                    e.s("js variant ty must be a js.tagged type, not "),
                                    ty_desc(e, e.v("tt")),
                                )
                            ),
                        ),
                    ],
                ),
                tm.fail_gathered(e, "__vrc", tm.fail_ret(e)),
                *_part_read(e, "__vrk", [("vkey", e.mb.types_constkey())]),
                *_part_read(e, "__vrt", [("tt", ty(e))]),
                e.let("vfind", e.rec(e.p("i", e.int_of(0)), e.p("at", e.int_of(0)))),
                e.let("pl", e.list_new(ty(e))),
                e.foreach(
                    acc(e, xx(e), e.v("tt"), "jtagged_m", "variants"),
                    "vr0",
                    e.seq(
                        e.if_only(
                            e.eq(e.fld(e.v("vr0"), "key"), e.v("vkey")),
                            e.seq(
                                e.mb.set(e.fld(e.v("vfind"), "at"), e.fld(e.v("vfind"), "i")),
                                push(e, e.v("pl"), e.fld(e.v("vr0"), "ty")),
                            ),
                        ),
                        e.incr(e.fld(e.v("vfind"), "i")),
                    ),
                ),
                e.if_only(
                    e.eq(_count(e, e.v("pl")), e.int_of(0)),
                    ret_m(
                        e,
                        err_cve(
                            e,
                            loc(e),
                            e.cat(
                                ty_desc(e, e.v("tt")),
                                e.s(" has no variant "),
                                tm.key_str(e, e.v("vkey")),
                            ),
                        ),
                    ),
                ),
                _definition_wrapper(
                    e,
                    mk(
                        e,
                        "jt_variant",
                        e.p("ty", e.v("tt")),
                        e.p("key", e.v("vkey")),
                        e.p("index", e.fld(e.v("vfind"), "at")),
                        e.p("payload", e.call_m(e.v("pl"), "get", e.int_of(0))),
                    ),
                ),
            ]
        else:
            stmts += [
                *_definition_name(e),
                e.let(
                    "obt",
                    mk(
                        e,
                        "jt_obj",
                        e.p("id", tm.fresh_unique(e)),
                        e.p("name", e.v("name")),
                        e.p("fields", e.list_new(_member_t(e))),
                        e.p("methods", e.list_new(_member_t(e))),
                        e.p("index", e.list_new(_member_t(e))),
                        e.p(
                            "artifact_id",
                            e.opt_none(e.mb.builtin("types", "artifact_id_source")),
                        ),
                    ),
                ),
                ret_m(e, ok_cve(e, _jgfn_staged(e, e.lower(e.mb.as_(e.v("obt"), ty(e)))))),
            ]
    target_mb.const_fn(e, x, kind + "_b", "js." + kind, body(e, *stmts))


def _declaration_fns(e, y):
    """The declarations as host functions: `global_fn{name, ty}` (a js global of type `ty`), `var_fn{mod, name, ty}`
    (a module variable, declared) and `func_fn{mod, name, params, ty, body}` (a function compiled into the module);
    each yields the lowering wrapper over `jglobal` naming the symbol, so a declaration is a host value, and an empty
    of that type (the place it names) inside a js body."""
    mod_t = e.fld(e.v("mod_o"), "type")

    def wrap(name, ty_):
        return tm.lower_wrap(
            e,
            e.call(
                e.fld(e.lower_v("k"), "jglobal_new"),
                e.rec(e.p("name", name), e.p("ty", ty_)),
            ),
        )

    tm.fn_def(
        e,
        y,
        "js",
        "global_fn",
        e.rec(e.p("name", str_(e)), e.p("ty", ty(e))),
        e.mb.eval_value(),
    )
    tm.fn_impl(e, y, "global_fn", body(e, e.ret(wrap(a(e, "name"), a(e, "ty")))))
    tm.fn_def(
        e,
        y,
        "js",
        "var_fn",
        e.rec(e.p("mod", mod_t), e.p("name", str_(e)), e.p("ty", ty(e))),
        e.mb.eval_value(),
    )
    tm.fn_impl(
        e,
        y,
        "var_fn",
        body(
            e,
            e.let(
                "n",
                e.call_m(e.call_m(a(e, "mod"), "m", e.tup()), "variable", a(e, "name")),
            ),
            e.ret(wrap(e.v("n"), a(e, "ty"))),
        ),
    )
    tm.fn_def(
        e,
        y,
        "js",
        "func_fn",
        e.rec(
            e.p("mod", mod_t),
            e.p("name", str_(e)),
            e.p("params", e.list_type(str_(e))),
            e.p("ty", ty(e)),
            e.p("body", e.mb.types_expr()),
        ),
        e.mb.eval_value(),
    )
    tm.fn_module_throws(e, "func_fn")
    tm.fn_impl(
        e,
        y,
        "func_fn",
        body(
            e,
            e.let(
                "sym",
                module_must(
                    e,
                    e.call_m(
                        e.call_m(a(e, "mod"), "m", e.tup()),
                        "func",
                        e.rec(
                            e.p("name", a(e, "name")),
                            e.p("params", a(e, "params")),
                            e.p("ty", a(e, "ty")),
                            e.p("body", a(e, "body")),
                        ),
                    ),
                ),
            ),
            e.ret(wrap(e.v("sym"), a(e, "ty"))),
        ),
    )
    # `h_fn{params, ret, throws}`: a function type from a host list of parameter types (`fn` takes a tuple: this is
    # for host code building signatures from lists, as a library building glue over a spec does); `h_ctor` the same
    # for a constructor's type.
    for hname, obj in [("h_fn", "jt_fn"), ("h_ctor", "jt_ctor")]:
        _h_callable(e, y, hname, obj)
    tm.fn_def(
        e,
        y,
        "js",
        "gen_fn",
        e.rec(
            e.p("mod", mod_t),
            e.p("name", str_(e)),
            e.p("params", e.list_type(str_(e))),
            e.p("ty", ty(e)),
            e.p("loc", loc_t(e)),
            e.p("gen", e.mb.eval_value()),
        ),
        e.mb.eval_value(),
    )
    tm.fn_module_throws(e, "gen_fn")
    tm.fn_impl(
        e,
        y,
        "gen_fn",
        body(
            e,
            e.let(
                "sym",
                module_must(
                    e,
                    e.call_m(
                        e.call_m(a(e, "mod"), "m", e.tup()),
                        "func_gen",
                        e.rec(
                            e.p("name", a(e, "name")),
                            e.p("params", a(e, "params")),
                            e.p("ty", a(e, "ty")),
                            e.p("loc", a(e, "loc")),
                            e.p("gen", a(e, "gen")),
                        ),
                    ),
                ),
            ),
            e.ret(wrap(e.v("sym"), a(e, "ty"))),
        ),
    )


def module(e):
    x = []
    entries = []
    for b in range(256):
        if b == ord('"'):
            text = '\\"'
        elif b == ord("\\"):
            text = "\\\\"
        elif b == ord("\n"):
            text = "\\n"
        elif b == ord("\r"):
            text = "\\r"
        elif b == ord("\t"):
            text = "\\t"
        elif b < 32 or b == 127:
            text = "\\u%04x" % b
        else:
            text = ""
        # keyed by the byte as `eval.str_utf8` yields it: signed, so the bytes of non-ASCII text are negative
        entries.append(e.p(str(b if b < 128 else b - 256), e.s(text)))
    escape_table = e.map_new(str_(e), str_(e), *entries)
    x.append(e.let("values", e.import_local("values", values.FILE)))
    bind_value_aspects(e, x)
    x.append(e.let("errs", e.import_local("errs", errs.FILE)))
    x.append(e.let("srcmap", e.import_local("srcmap", srcmap.FILE)))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    def_iface(e, x, "jtype_m", e.p("tag", str_(e)), e.p("base", ty(e)))
    for m in [
        "jnumber_m",
        "jbigint_m",
        "jbool_m",
        "jstring_m",
        "jnull_m",
        "jundef_m",
        "jvoid_m",
        "jany_m",
    ]:
        def_iface(e, x, m)
    for m in ["jfn_m", "jctor_m"]:
        def_iface(
            e,
            x,
            m,
            e.p("params", e.list_type(ty(e))),
            e.p("ret", ty(e)),
            e.p("throws", e.call(e.mb.types_option(), ty(e))),
        )
    def_iface(e, x, "jglobal_m", e.p("name", str_(e)), e.p("ty", ty(e)))
    # A function dependency's cell: made when the dependency is declared, holding its unit (a `jfunc`, as an
    # `eval.value`) once its body is compiled, or the body's compile errors; a body using the dependency records the
    # cell, so a dependency declared before it is implemented (mutual recursion) is found by the assembler.
    tm.dep_cell(e, x, "jcell", "js dependency cell")
    tm.def_record(e, x, "jdepuse", "js dependency use", [("cell", tm.t(e, "jcell")), ("loc", tm.loc_t(e))])
    def_iface(e, x, "jfdep_m", *[e.p(f, ft) for f, ft in _fdep_fields(e)])
    def_iface(e, x, "jddep_m", *[e.p(f, ft) for f, ft in _ddep_fields(e)])
    def_iface(e, x, "jarray_m", e.p("elem", ty(e)))
    def_iface(e, x, "jcursor_m", e.p("elem", ty(e)))
    def_iface(
        e,
        x,
        "jrec_m",
        e.p("keys", e.list_type(e.mb.types_constkey())),
        e.p("elems", e.list_type(ty(e))),
        e.p("id", tm.unique_t(e)),
        e.p("nominal", bool_t(e)),
    )
    # A method value's form: a member call `recv.name(args)` or a wrapping function `js(recv)` (the numeric
    # conversions); the receiver is the value's expression either way.
    x.append(e.let("jmform_u", e.call_m0(e.v("d"), "union")))
    for name, tag, fields in [
        ("jmf_dot", "dot", [("name", str_(e))]),
        ("jmf_wrap", "wrap", [("js", str_(e))]),
    ]:
        x.append(
            e.let(
                name,
                e.call_m(
                    e.v("jmform_u"),
                    "variant",
                    e.rec(
                        e.p("tag", e.s(tag)),
                        e.p("type_ref", e.rec(*[e.p(f, ft) for f, ft in fields])),
                    ),
                ),
            )
        )
    def_iface(e, x, "jmethod_m", e.p("form", t(e, "jmform_u")), e.p("sig", ty(e)))
    def_iface(e, x, "jobj_m", e.p("id", tm.unique_t(e)), e.p("name", str_(e)))
    def_iface(e, x, "junion_m", e.p("variants", _variants_t(e)))
    def_iface(e, x, "jtagged_m", e.p("variants", _variants_t(e)), e.p("id", tm.unique_t(e)), e.p("nominal", bool_t(e)))
    def_iface(e, x, "jvariant_m", e.p("ty", ty(e)), e.p("key", e.mb.types_constkey()))
    def_iface(e, x, "jmref_m", e.p("object", ty(e)), e.p("name", str_(e)))
    def_iface(
        e,
        x,
        "jimpl_m",
        e.p("id", tm.unique_t(e)),
        e.p("object", ty(e)),
        e.p("inner", ty(e)),
        e.p("methods", _members_t(e)),
    )
    def_iface(e, x, "jinew_m", e.p("ty", ty(e)))
    def_iface(e, x, "jinst_m")
    def_iface(e, x, "jlabel_m")
    def_iface(e, x, "jmod_m")
    def_iface(e, x, "jbinding_m")
    def_iface(e, x, "jthrow_m")
    def_iface(e, x, "jpanic_m")
    def_obj(
        e,
        x,
        "jinst",
        "js statement",
        e.rec(
            e.p("text", str_(e)),
            e.p("loc", loc_t(e)),
            e.p("label", e.call(e.mb.types_option(), str_(e))),
        ),
    )
    def_obj(
        e,
        x,
        "jlabel",
        "js block label",
        e.rec(e.p("key", e.types_jump_key()), e.p("name", str_(e))),
    )
    def_obj(e, x, "jcode", "js code", e.rec(e.p("insts", _insts_t(e))))
    x.append(e.impl_interface(e.v("jcode"), e.mb.builtin("eval", "code_dyn")))
    method(e, x, "jcode", "insts", e.tup(), _insts_t(e), in_(e, "insts"))
    def_obj(
        e,
        x,
        "jval",
        "js value",
        e.rec(
            e.p("ty", ty(e)),
            e.p("expr", str_(e)),
            e.p("temp", bool_t(e)),
            e.p("place", bool_t(e)),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("jval"),
            e.fld(e.v("values"), "retag"),
            e.p(
                "retag",
                _jval(e, e.v("arg"), in_(e, "expr"), in_(e, "temp"), in_(e, "place")),
            ),
        )
    )
    # Module text: the lines and, parallel, the source location each maps to (none for text with no source
    # location; the frame is resolved when the application renders). Two primitive lists: text of any size exports
    # as a few artifacts.
    tm.def_record(
        e,
        x,
        "jtext",
        "js module text",
        [("lines", e.list_type(str_(e))), ("locs", e.list_type(_loc_opt_t(e)))],
    )
    # (statements: a call is a value-free line, usable as a conditional's body)
    x.append(
        e.method_impl(
            e.v("jtext"),
            "add",
            e.rec(e.p("text", str_(e)), e.p("loc", _loc_opt_t(e))),
            e.option_type_none(),
            e.stage(e.seq(push(e, in_(e, "lines"), a(e, "text")), push(e, in_(e, "locs"), a(e, "loc")))),
        )
    )
    x.append(
        e.method_impl(
            e.v("jtext"),
            "add_all",
            t(e, "jtext"),
            e.option_type_none(),
            e.stage(
                e.seq(
                    e.foreach(e.call_m(e.v("arg"), "lines", e.tup()), "l0", push(e, in_(e, "lines"), e.v("l0"))),
                    e.foreach(e.call_m(e.v("arg"), "locs", e.tup()), "l1", push(e, in_(e, "locs"), e.v("l1"))),
                )
            ),
        )
    )
    # A compiled function (a unit): its text (lines and locations), with `needs` (a `jneeds`, as an `eval.value`)
    # from the builder it was compiled in.
    tm.def_record(
        e,
        x,
        "jfunc",
        "js function",
        [
            ("sym", str_(e)),
            ("name", str_(e)),
            ("text", t(e, "jtext")),
            ("needs", e.mb.eval_value()),
        ],
    )
    # What a unit needs, shared with its builder's lists: the builder's units, its module statements (declared
    # variables) and the dependency cells it uses. Plain data: a dependency exports it with its unit.
    def_obj(
        e,
        x,
        "jneeds",
        "js needs",
        e.rec(
            e.p("id", tm.unique_t(e)),
            e.p("funcs", e.list_type(t(e, "jfunc"))),
            e.p("stmts", t(e, "jtext")),
            e.p("uses", e.list_type(t(e, "jdepuse"))),
        ),
    )
    for fld, fty in [
        ("id", tm.unique_t(e)),
        ("funcs", e.list_type(t(e, "jfunc"))),
        ("stmts", t(e, "jtext")),
        ("uses", e.list_type(t(e, "jdepuse"))),
    ]:
        accessor(e, x, "jneeds", fld, fty)
    # `jneeds.gather`: the needs closure (tm.needs_gather); a dependency used but never implemented fails it.
    tm.needs_gather(e, x, "jneeds", "jfunc", "js")
    # A `jmod` is a function builder (what a function body compiles into: its counters, labels, and the items it
    # needs) and, for the one made by `js()`, the assembler of the application: `render` collects the units reachable
    # from its `funcs` through their needs and renders them with the module's statements and exports.
    def_obj(
        e,
        x,
        "jmod",
        "js module",
        e.rec(
            e.p("id", tm.unique_t(e)),
            e.p("n", int_t(e)),
            e.p("xx", e.call(e.mb.types_option(), e.types_expr_context())),
            e.p("funcs", e.list_type(t(e, "jfunc"))),
            e.p("stmts", t(e, "jtext")),
            e.p("exports", e.list_type(str_(e))),
            e.p("frames", e.fld(e.v("srcmap"), "table_t")),
            e.p("labels", e.list_type(t(e, "jlabel"))),
            e.p("uses", e.list_type(t(e, "jdepuse"))),
        ),
    )
    # `id`: the function compile this context stands for (its builder's identity).
    def_obj(e, x, "jtarget", "js target", e.rec(e.p("mod", _jmod_t(e))))
    def_obj(e, x, "jbinding", "js binding", e.rec(e.p("name", str_(e)), e.p("ty", ty(e))))
    # the same variable as a parameter slot of another type (values.atz's `retag_slot`: a borrow parameter's slot
    # viewed as its reference type's)
    x.append(
        e.impl_interface(
            e.v("jbinding"),
            e.fld(e.v("values"), "retag_slot"),
            e.p("retag_slot", mk(e, "jbinding", e.p("name", in_(e, "name")), e.p("ty", e.v("arg")))),
        )
    )
    for obj, desc in [
        ("jt_number", "js number type"),
        ("jt_bigint", "js bigint type"),
        ("jt_bool", "js bool type"),
        ("jt_string", "js string type"),
        ("jt_null", "js null type"),
        ("jt_undefined", "js undefined type"),
        ("jt_void", "js void type"),
        ("jt_any", "js any type"),
    ]:
        def_obj(e, x, obj, desc, e.tup())
    for obj, desc in [
        ("jt_fn", "js function type"),
        ("jt_ctor", "js constructor type"),
    ]:
        def_obj(
            e,
            x,
            obj,
            desc,
            e.rec(
                e.p("params", e.list_type(ty(e))),
                e.p("ret", ty(e)),
                e.p("throws", e.call(e.mb.types_option(), ty(e))),
            ),
        )
    def_obj(e, x, "jglobal", "js global", e.rec(e.p("name", str_(e)), e.p("ty", ty(e))))
    def_obj(e, x, "jt_array", "js array type", e.rec(e.p("elem", ty(e))))
    def_obj(e, x, "jt_cursor", "js array cursor type", e.rec(e.p("elem", ty(e))))
    def_obj(
        e,
        x,
        "jt_rec",
        "js record type",
        e.rec(
            e.p("id", tm.unique_t(e)),
            e.p("named", e.call(e.mb.types_option(), str_(e))),
            e.p("impl", bool_t(e)),
            e.p("keys", e.list_type(e.mb.types_constkey())),
            e.p("elems", e.list_type(ty(e))),
        ),
    )
    def_obj(
        e,
        x,
        "jt_method",
        "js method type",
        e.rec(e.p("form", t(e, "jmform_u")), e.p("sig", ty(e))),
    )
    def_obj(
        e,
        x,
        "jt_obj",
        "js object type",
        e.rec(
            e.p("id", tm.unique_t(e)),
            e.p("name", str_(e)),
            e.p("fields", _members_t(e)),
            e.p("methods", _members_t(e)),
            e.p("index", _members_t(e)),
            e.p("artifact_id", _artifact_id_opt_t(e)),
        ),
    )
    def_obj(e, x, "jobj_exporter", "js object type exporter", e.tup())
    def_obj(e, x, "jt_union", "js union type", e.rec(e.p("variants", _variants_t(e))))
    def_obj(
        e,
        x,
        "jt_tagged",
        "js tagged union type",
        e.rec(
            e.p("id", tm.unique_t(e)),
            e.p("named", e.call(e.mb.types_option(), str_(e))),
            e.p("impl", bool_t(e)),
            e.p("variants", _variants_t(e)),
        ),
    )
    def_obj(
        e,
        x,
        "jt_variant",
        "js variant constructor",
        e.rec(e.p("ty", ty(e)), e.p("key", e.mb.types_constkey()), e.p("index", int_t(e)), e.p("payload", ty(e))),
    )
    def_obj(
        e,
        x,
        "jt_mref",
        "js method reference",
        e.rec(e.p("object", ty(e)), e.p("name", str_(e)), e.p("sig", ty(e))),
    )
    def_obj(
        e,
        x,
        "jt_impl",
        "js implementation type",
        e.rec(
            e.p("id", tm.unique_t(e)),
            e.p("name", str_(e)),
            e.p("object", ty(e)),
            e.p("inner", ty(e)),
            e.p("methods", _members_t(e)),
        ),
    )
    def_obj(e, x, "jt_inew", "js implementation constructor", e.rec(e.p("ty", ty(e))))
    def_obj(e, x, "jthrow", "js throw", e.tup())
    def_obj(e, x, "jpanic", "js panic", e.tup())
    tm.def_empty_binding(e, x, "jebinding", "js empty value binding")

    _fn_def(e, x, "h_insts", code_t(e), _insts_t(e))
    _fn_def(e, x, "h_code", _insts_t(e), code_t(e))
    _fn_def(e, x, "h_resolve", _insts_t(e), _insts_t(e))
    x.append(e.let("h_append_b", e.def_func(e.v("d"), "js.h_append")))
    x.append(e.let("h_append", e.fld(e.v("h_append_b"), "func")))
    e.fn_sigs["h_append"] = [
        e.rec(e.p("out", _insts_t(e)), e.p("code", code_t(e))),
        e.option_type_none(),
        e.option_type_none(),
    ]
    _fn_def(
        e,
        x,
        "h_is_js",
        e.rec(e.p("xx", xx_t(e)), e.p("cv", cve_t(e))),
        e.mb.types_bool(),
    )
    _fn_def(
        e,
        x,
        "h_args",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("cv", cve_t(e)),
            e.p("params", e.list_type(ty(e))),
        ),
        e.mb.call(e.mb.types_eresult(), _args_t(e)),
    )
    _fn_def(e, x, "h_const_str", e.rec(e.p("xx", xx_t(e)), e.p("cv", cve_t(e))), str_(e))
    _fn_def(e, x, "h_str_lit", str_(e), str_(e))

    fn_impl(
        e,
        x,
        "h_insts",
        body(
            e,
            e.ret(
                e.match_of(
                    e.v("arg"),
                    "c",
                    None,
                    e.p("none", _insts_new(e)),
                    e.p(
                        "target",
                        e.match_er(
                            e.call_m(e.v("c"), "cast", lt(e, "jcode")),
                            "r",
                            e.call_m(e.v("r"), "insts", e.tup()),
                            e.mb.panic(e.s("js: code belongs to another target")),
                        ),
                    ),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_code",
        body(
            e,
            e.ret(e.mb.as_(mk_arg(e, "jcode", e.rec(e.p("insts", e.v("arg")))), code_t(e))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_append",
        body(
            e,
            e.foreach(hf(e, "h_insts", a(e, "code")), "i", push(e, a(e, "out"), e.v("i"))),
        ),
    )
    # A region's statements laid out: each landing wraps everything before it in the region in its labeled block. The
    # block's returns all come after the region's start, so a block opening there encloses them; blocks landing later
    # enclose the earlier ones.
    fn_impl(
        e,
        x,
        "h_resolve",
        body(
            e,
            _cell(e, "out", _insts_new(e)),
            e.foreach(
                e.v("arg"),
                "i0",
                e.match_of(
                    e.call_m(e.v("i0"), "label", e.tup()),
                    "l",
                    None,
                    e.p(
                        "some",
                        e.seq(
                            e.let("w", _insts_new(e)),
                            push(
                                e,
                                e.v("w"),
                                _inst(
                                    e,
                                    e.cat(e.v("l"), e.s(": {")),
                                    e.call_m(e.v("i0"), "loc", e.tup()),
                                ),
                            ),
                            e.foreach(
                                _cv(e, "out"),
                                "o",
                                push(
                                    e,
                                    e.v("w"),
                                    _inst(
                                        e,
                                        e.cat(
                                            e.s("  "),
                                            e.call_m(e.v("o"), "text", e.tup()),
                                        ),
                                        e.call_m(e.v("o"), "loc", e.tup()),
                                    ),
                                ),
                            ),
                            push(
                                e,
                                e.v("w"),
                                _inst(
                                    e,
                                    e.call_m(e.v("i0"), "text", e.tup()),
                                    e.call_m(e.v("i0"), "loc", e.tup()),
                                ),
                            ),
                            e.mb.set(_cv(e, "out"), e.v("w")),
                        ),
                    ),
                    e.p("none", push(e, _cv(e, "out"), e.v("i0"))),
                ),
            ),
            e.ret(_cv(e, "out")),
        ),
    )
    fn_impl(
        e,
        x,
        "h_is_js",
        body(
            e,
            e.ret(
                e.if_else(
                    cve_has(e, a(e, "cv")),
                    has(e, xx(e), cve_type(e, a(e, "cv")), "jtype_m"),
                    e.b(False),
                )
            ),
        ),
    )
    args_t = _args_t(e)
    fn_impl(
        e,
        x,
        "h_args",
        body(
            e,
            e.let("__ec", e.call(errs_fn(e, "collector"), e.tup())),
            count_let(e, "np"),
            count_loop(e, "np", a(e, "params")),
            e.let("elems", e.list_new(cve_t(e))),
            e.if_else(
                e.eq(e.fld(e.v("np"), "v"), num(e, 1)),
                push(e, e.v("elems"), a(e, "cv")),
                e.seq(
                    e.if_only(
                        e.not_(cve_has(e, a(e, "cv"))),
                        ret_m(
                            e,
                            e.eresult_err(
                                args_t,
                                loc(e),
                                e.s("js: the call argument has no value"),
                            ),
                        ),
                    ),
                    e.let(
                        "tk",
                        tm.tuple_parts(e, xx(e), loc(e), a(e, "cv")),
                    ),
                    e.if_only(
                        e.not_(e.fld(e.v("tk"), "is_some")),
                        ret_m(
                            e,
                            e.eresult_err(
                                args_t,
                                loc(e),
                                e.s("js: the call arguments must be a tuple"),
                            ),
                        ),
                    ),
                    e.foreach(
                        e.fld(e.v("tk"), "value"),
                        "er",
                        e.match_er(
                            e.v("er"),
                            "__r",
                            push(e, e.v("elems"), e.v("__r")),
                            e.foreach(e.v("__r"), "__e", push(e, e.v("__ec"), e.v("__e"))),
                        ),
                    ),
                ),
            ),
            e.if_only(
                e.not_(e.eq(e.fld(e.v("__ec"), "len"), e.int_of(0))),
                ret_m(e, e.eresult_errs(args_t, e.v("__ec"))),
            ),
            count_let(e, "ne"),
            count_loop(e, "ne", e.v("elems")),
            e.if_only(
                e.not_(e.eq(e.fld(e.v("ne"), "v"), e.fld(e.v("np"), "v"))),
                ret_m(
                    e,
                    e.eresult_err(
                        args_t,
                        loc(e),
                        e.cat(
                            e.s("js: the call takes "),
                            to_str(e, e.fld(e.v("np"), "v")),
                            e.s(" arguments, not "),
                            to_str(e, e.fld(e.v("ne"), "v")),
                        ),
                    ),
                ),
            ),
            e.let("out", _insts_new(e)),
            e.let("exprs", e.list_new(str_(e))),
            e.let("i", e.rec(e.p("v", e.int_of(0)))),
            e.foreach(
                a(e, "params"),
                "pt",
                e.seq(
                    e.match_er(
                        cast_value(
                            e,
                            xx(e),
                            loc(e),
                            e.v("pt"),
                            e.call_m(e.v("elems"), "get", e.fld(e.v("i"), "v")),
                        ),
                        "__r",
                        e.seq(
                            _append_code(e, e.v("out"), cve_code(e, e.v("__r"))),
                            push(e, e.v("exprs"), _jv_expr(e, e.v("__r"))),
                        ),
                        e.foreach(e.v("__r"), "__e", push(e, e.v("__ec"), e.v("__e"))),
                    ),
                    e.incr(e.fld(e.v("i"), "v")),
                ),
            ),
            e.if_only(
                e.not_(e.eq(e.fld(e.v("__ec"), "len"), e.int_of(0))),
                ret_m(e, e.eresult_errs(args_t, e.v("__ec"))),
            ),
            e.ret(
                e.eresult_ok(
                    args_t,
                    e.rec(e.p("code", _code_of(e, e.v("out"))), e.p("exprs", e.v("exprs"))),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_const_str",
        body(
            e,
            e.let(
                "sk",
                lookup(e, xx(e), cve_type(e, a(e, "cv")), e.mb.eval_aspect_string_const()),
            ),
            e.if_only(
                e.not_(e.fld(e.v("sk"), "is_some")),
                e.mb.panic(e.s("js: expected a constant string")),
            ),
            e.ret(
                bim(
                    e,
                    e.mb.eval_aspect_string_const(),
                    "get",
                    e.fld(e.v("sk"), "value"),
                    cve_value(e, a(e, "cv")),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_str_lit",
        body(
            e,
            e.let("table", escape_table),
            e.let("out", e.list_new(e.mb.types_byte())),
            _push_utf8(e, e.v("out"), e.s('"')),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), e.v("arg")),
                "b",
                e.seq(
                    e.let(
                        "esc",
                        e.call_m(e.v("table"), "get", to_str(e, e.mb.as_(e.v("b"), int_t(e)))),
                    ),
                    e.if_else(
                        e.eq(e.v("esc"), e.s("")),
                        push(e, e.v("out"), e.v("b")),
                        _push_utf8(e, e.v("out"), e.v("esc")),
                    ),
                ),
            ),
            _push_utf8(e, e.v("out"), e.s('"')),
            e.ret(
                e.match_of(
                    e.call(e.eval_builtin("str_from_utf8"), e.v("out")),
                    "__s",
                    None,
                    e.p("some", e.v("__s")),
                    e.p("none", e.mb.panic(e.s("js: string literal is not valid UTF-8"))),
                )
            ),
        ),
    )

    accessor(e, x, "jinst", "text", str_(e))
    accessor(e, x, "jinst", "loc", loc_t(e))
    accessor(e, x, "jinst", "label", e.call(e.mb.types_option(), str_(e)))
    accessor(e, x, "jlabel", "key", e.types_jump_key())
    accessor(e, x, "jlabel", "name", str_(e))
    accessor(e, x, "jval", "expr", str_(e))
    accessor(e, x, "jval", "ty", ty(e))
    accessor(e, x, "jval", "temp", bool_t(e))
    accessor(e, x, "jval", "place", bool_t(e))
    x.append(
        e.impl_interface(
            e.v("jval"),
            e.mb.eval_value(),
            e.p("type", in_(e, "ty")),
            e.p("artifact_exporter", tm.artifact_exporter_impl(e, "jval")),
        )
    )
    accessor(e, x, "jtarget", "mod", _jmod_t(e))
    accessor(e, x, "jmod", "id", tm.unique_t(e))
    accessor(e, x, "jmod", "funcs", e.list_type(t(e, "jfunc")))
    accessor(e, x, "jmod", "stmts", t(e, "jtext"))
    accessor(e, x, "jmod", "uses", e.list_type(t(e, "jdepuse")))
    tm.builder_child(e, x, "jmod", lambda id_: _mod_new_stmts(e, id_))
    # `needs()`: this builder's items as a unit's needs (the same lists).
    method(
        e,
        x,
        "jmod",
        "needs",
        e.tup(),
        t(e, "jneeds"),
        mk(
            e,
            "jneeds",
            e.p("id", in_(e, "id")),
            e.p("funcs", in_(e, "funcs")),
            e.p("stmts", in_(e, "stmts")),
            e.p("uses", in_(e, "uses")),
        ),
    )
    tm.use_cell_method(e, x, "jmod", "jcell", "jdepuse")
    accessor(e, x, "jbinding", "name", str_(e))
    x.append(e.impl_interface(e.v("jbinding"), e.mb.eval_binding_slot()))
    for vo in ["jinst", "jlabel", "jmod"]:
        marker_type(e, x, vo, vo, vo + "_m", e.aspect_dispatch(lv(e, vo + "_m_id")))
        x.append(e.impl_interface(e.v(vo), t(e, vo + "_m")))
    x.append(
        e.impl_interface(
            e.v("jbinding"),
            e.mb.eval_binding(),
            e.p(
                "use",
                ok_cve(e, cv_of(e, a(e, "code"), _jval(e, in_(e, "ty"), in_(e, "name"), place=True))),
            ),
            e.p("drop", binding_drop_body(e)),
            e.p("fork", outer(e)),
            e.p("merge", e.eresult_ok(e.mb.eval_binding(), outer(e))),
        )
    )

    method(e, x, "jmod", "xx", e.tup(), e.types_expr_context(), in_(e, "xx", "value"))
    x.append(
        e.method_impl(
            e.v("jmod"),
            "set_xx",
            e.types_expr_context(),
            e.option_type_none(),
            e.stage(e.mb.set(in_(e, "xx"), e.opt_some(e.types_expr_context(), e.v("arg")))),
        )
    )
    method(
        e,
        x,
        "jmod",
        "fresh",
        e.tup(),
        str_(e),
        e.seq(
            e.let("n", in_(e, "n")),
            e.incr(in_(e, "n")),
            e.ret(e.cat(e.s("$"), to_str(e, e.v("n")))),
        ),
    )
    # The label of a block's jump key: minted on the first exit or landing that names it.
    method(
        e,
        x,
        "jmod",
        "label_of",
        e.types_jump_key(),
        str_(e),
        body(
            e,
            e.foreach(
                in_(e, "labels"),
                "l",
                e.if_only(
                    e.eq(e.call_m(e.v("l"), "key", e.tup()), e.v("arg")),
                    ret_m(e, e.call_m(e.v("l"), "name", e.tup())),
                ),
            ),
            e.let("n", in_(e, "n")),
            e.incr(in_(e, "n")),
            e.let("name", e.cat(e.s("$L"), to_str(e, e.v("n")))),
            push(
                e,
                in_(e, "labels"),
                mk(e, "jlabel", e.p("key", e.v("arg")), e.p("name", e.v("name"))),
            ),
            e.ret(e.v("name")),
        ),
    )
    # A label no jump key names: a block the target places itself (a try's join).
    method(
        e,
        x,
        "jmod",
        "label_fresh",
        e.tup(),
        str_(e),
        e.seq(
            e.let("n", in_(e, "n")),
            e.incr(in_(e, "n")),
            e.ret(e.cat(e.s("$L"), to_str(e, e.v("n")))),
        ),
    )
    # A name unique in this builder and across every compile, from a hint: `<hint>$<this builder's identity>$<n>`
    # (the hint only makes the output readable); the module's whole text runs in a function scope, so no name
    # reaches the page.
    method(
        e,
        x,
        "jmod",
        "mint",
        str_(e),
        str_(e),
        e.seq(
            e.let("n", in_(e, "n")),
            e.incr(in_(e, "n")),
            e.ret(e.cat(_sym_of(e, e.v("arg"), in_(e, "id")), e.s("$"), to_str(e, e.v("n")))),
        ),
    )
    # `context({params, exc})`: the expression context a function body is compiled in: a scope binding each
    # parameter to its own variable, this module as the target, the function's exception type.
    method(
        e,
        x,
        "jmod",
        "context",
        e.rec(e.p("params", _params_t(e)), e.p("exc", e.call(e.mb.types_option(), ty(e)))),
        e.types_expr_context(),
        e.seq(
            e.let("entries", e.map_new(e.mb.types_constkey(), e.mb.eval_binding())),
            e.foreach(
                a(e, "params"),
                "pn",
                e.call_m(
                    e.v("entries"),
                    "put",
                    e.tup(
                        e.fld(e.v("pn"), "name"),
                        mk(
                            e,
                            "jbinding",
                            e.p("name", e.fld(e.v("pn"), "name")),
                            e.p("ty", e.fld(e.v("pn"), "ty")),
                        ),
                    ),
                ),
            ),
            e.let("vx", e.call(e.eval_builtin("eval_context"), e.tup())),
            e.let(
                "sc",
                e.call(
                    e.eval_builtin("scope"),
                    e.rec(e.p("vx", e.v("vx")), e.p("entries", e.v("entries"))),
                ),
            ),
            e.let("tgt", mk(e, "jtarget", e.p("mod", outer(e)))),
            e.ret(
                e.call(
                    e.eval_builtin("expr_context"),
                    e.rec(
                        e.p("scope", e.v("sc")),
                        e.p("target", e.mb.as_(e.v("tgt"), e.mb.eval_target())),
                        e.p("vx", e.v("vx")),
                        e.p("exception_type", a(e, "exc")),
                    ),
                )
            ),
        ),
    )
    method(
        e,
        x,
        "jmod",
        "lower",
        e.rec(
            e.p("params", _params_t(e)),
            e.p("exc", e.call(e.mb.types_option(), ty(e))),
            e.p("body", e.mb.types_expr()),
        ),
        er_cve_t(e),
        body(
            e,
            e.let(
                "ctx",
                e.call_m(
                    outer(e),
                    "context",
                    e.rec(e.p("params", a(e, "params")), e.p("exc", a(e, "exc"))),
                ),
            ),
            e.let(
                "r",
                unwrap_cve_m(
                    e,
                    e.call(
                        e.mb.eval_const_eval_function(),
                        e.rec(e.p("xx", e.v("ctx")), e.p("staged", a(e, "body"))),
                    ),
                ),
            ),
            tm.fn_result_check(
                e,
                e.v("ctx"),
                e.call(e.eval_builtin("expr_loc"), a(e, "body")),
                e.v("r"),
                lambda errs: ret_m(e, e.eresult_errs(cve_t(e), errs)),
            ),
            e.ret(ok_cve(e, e.v("r"))),
        ),
    )
    # `func({name, params, ty, body})`: a function minted from `name`, compiled from its staged body (`func_at`) in a
    # builder of its own (its needs are the unit's), its unit taken into this builder's.
    method(
        e,
        x,
        "jmod",
        "func",
        e.rec(
            e.p("name", str_(e)),
            e.p("params", e.list_type(str_(e))),
            e.p("ty", ty(e)),
            e.p("body", e.mb.types_expr()),
        ),
        er_str_t(e),
        body(
            e,
            e.let("c", e.call_m(outer(e), "child", tm.fresh_unique(e))),
            e.let(
                "r",
                e.call_m(
                    e.v("c"),
                    "func_at",
                    e.rec(
                        e.p("sym", e.call_m(outer(e), "mint", a(e, "name"))),
                        e.p("name", a(e, "name")),
                        e.p("params", a(e, "params")),
                        e.p("ty", a(e, "ty")),
                        e.p("body", a(e, "body")),
                    ),
                ),
            ),
            e.foreach(e.call_m(e.v("c"), "funcs", e.tup()), "u0", push(e, in_(e, "funcs"), e.v("u0"))),
            e.ret(e.v("r")),
        ),
    )
    # `func_at({sym, name, params, ty, body})`: the function `sym` (minted from `name`) compiled from its staged body.
    method(
        e,
        x,
        "jmod",
        "func_at",
        e.rec(
            e.p("sym", str_(e)),
            e.p("name", str_(e)),
            e.p("params", e.list_type(str_(e))),
            e.p("ty", ty(e)),
            e.p("body", e.mb.types_expr()),
        ),
        er_str_t(e),
        body(
            e,
            e.let("floc", e.call(e.eval_builtin("expr_loc"), a(e, "body"))),
            e.let("mxx", in_(e, "xx", "value")),
            e.let(
                "ps",
                e.call_m(
                    outer(e),
                    "typed_params",
                    e.rec(e.p("params", a(e, "params")), e.p("ty", a(e, "ty"))),
                ),
            ),
            e.let(
                "r",
                unwrap_m(
                    e,
                    e.call_m(
                        outer(e),
                        "lower",
                        e.rec(
                            e.p("params", e.v("ps")),
                            e.p("exc", acc(e, e.v("mxx"), a(e, "ty"), "jfn_m", "throws")),
                            e.p("body", a(e, "body")),
                        ),
                    ),
                    str_(e),
                ),
            ),
            e.ret(
                e.call_m(
                    outer(e),
                    "func_of",
                    e.rec(
                        e.p("sym", a(e, "sym")),
                        e.p("name", a(e, "name")),
                        e.p("params", a(e, "params")),
                        e.p("ty", a(e, "ty")),
                        e.p("loc", e.v("floc")),
                        e.p("r", e.v("r")),
                    ),
                )
            ),
        ),
    )
    # `typed_params({params, ty})`: the parameter names paired with the function type's parameter types.
    method(
        e,
        x,
        "jmod",
        "typed_params",
        e.rec(e.p("params", e.list_type(str_(e))), e.p("ty", ty(e))),
        _params_t(e),
        e.seq(
            e.let("mxx", in_(e, "xx", "value")),
            e.let("ptys", acc(e, e.v("mxx"), a(e, "ty"), "jfn_m", "params")),
            e.let("ps", e.list_new(_param_t(e))),
            e.let("pi", e.rec(e.p("v", e.int_of(0)))),
            e.foreach(
                a(e, "params"),
                "pn",
                e.seq(
                    push(
                        e,
                        e.v("ps"),
                        e.rec(
                            e.p("name", e.v("pn")),
                            e.p(
                                "ty",
                                e.call_m(e.v("ptys"), "get", e.fld(e.v("pi"), "v")),
                            ),
                        ),
                    ),
                    e.incr(e.fld(e.v("pi"), "v")),
                ),
            ),
            e.ret(e.v("ps")),
        ),
    )
    # `func_gen({name, params, ty, loc, gen})`: a function whose body the callable `gen` makes from its parameters:
    # `gen` is called (its function aspect, in the function's context) with the parameters as one tuple code value
    # and yields the body's code value, which the function returns as `func` returns a body's.
    method(
        e,
        x,
        "jmod",
        "func_gen",
        e.rec(
            e.p("name", str_(e)),
            e.p("params", e.list_type(str_(e))),
            e.p("ty", ty(e)),
            e.p("loc", loc_t(e)),
            e.p("gen", e.mb.eval_value()),
        ),
        er_str_t(e),
        body(
            e,
            e.let("c", e.call_m(outer(e), "child", tm.fresh_unique(e))),
            e.let("mxx", in_(e, "xx", "value")),
            e.let(
                "ps",
                e.call_m(
                    e.v("c"),
                    "typed_params",
                    e.rec(e.p("params", a(e, "params")), e.p("ty", a(e, "ty"))),
                ),
            ),
            e.let(
                "ctx",
                e.call_m(
                    e.v("c"),
                    "context",
                    e.rec(
                        e.p("params", e.v("ps")),
                        e.p("exc", acc(e, e.v("mxx"), a(e, "ty"), "jfn_m", "throws")),
                    ),
                ),
            ),
            e.let("pcvs", e.list_new(e.call(e.mb.types_eresult(), cve_t(e)))),
            e.foreach(
                e.v("ps"),
                "pn",
                push(
                    e,
                    e.v("pcvs"),
                    ok_cve(
                        e,
                        cv_of(
                            e,
                            code_none(e, a(e, "loc")),
                            _jval(
                                e,
                                e.fld(e.v("pn"), "ty"),
                                e.fld(e.v("pn"), "name"),
                                False,
                                True,
                            ),
                        ),
                    ),
                ),
            ),
            e.let("pparts", tm.parts_new(e)),
            count_let(e, "ppi"),
            e.foreach(
                e.v("pcvs"),
                "ppc",
                e.seq(
                    e.call_m(e.v("pparts"), "put", e.tup(tm.index_key(e, e.fld(e.v("ppi"), "v")), e.v("ppc"))),
                    e.incr(e.fld(e.v("ppi"), "v")),
                ),
            ),
            e.let(
                "ptuple",
                bim(
                    e,
                    e.mb.eval_target(),
                    "record",
                    e.mb.as_(mk(e, "jtarget", e.p("mod", e.v("c"))), e.mb.eval_target()),
                    e.rec(
                        e.p("xx", e.v("ctx")),
                        e.p("loc", a(e, "loc")),
                        e.p("code", code_none(e, a(e, "loc"))),
                        e.p("fields", e.v("pparts")),
                    ),
                ),
            ),
            e.let(
                "r",
                unwrap_m(
                    e,
                    bim(
                        e,
                        asp_iface(e, "function"),
                        "call",
                        lookup_v(
                            e,
                            e.v("ctx"),
                            tm.value_type(e, a(e, "gen")),
                            asp_iface(e, "function"),
                        ),
                        e.rec(
                            e.p("xx", e.v("ctx")),
                            e.p("loc", a(e, "loc")),
                            e.p(
                                "function",
                                cv_of(e, code_none(e, a(e, "loc")), a(e, "gen")),
                            ),
                            e.p("argument", e.v("ptuple")),
                        ),
                    ),
                    str_(e),
                ),
            ),
            tm.fn_result_check(
                e,
                e.v("ctx"),
                a(e, "loc"),
                e.v("r"),
                lambda errs: ret_m(e, e.eresult_errs(str_(e), errs)),
            ),
            e.let(
                "__fr",
                e.call_m(
                    e.v("c"),
                    "func_of",
                    e.rec(
                        e.p("sym", e.call_m(outer(e), "mint", a(e, "name"))),
                        e.p("name", a(e, "name")),
                        e.p("params", a(e, "params")),
                        e.p("ty", a(e, "ty")),
                        e.p("loc", a(e, "loc")),
                        e.p("r", e.v("r")),
                    ),
                ),
            ),
            e.foreach(e.call_m(e.v("c"), "funcs", e.tup()), "u0", push(e, in_(e, "funcs"), e.v("u0"))),
            e.ret(e.v("__fr")),
        ),
    )
    # `func_of({sym, name, params, ty, loc, r})`: the function `sym` (minted from `name`) over `params` from its
    # body's code value `r`: a result converted to the return type carries the body's code; otherwise the body's code
    # is all.
    method(
        e,
        x,
        "jmod",
        "func_of",
        e.rec(
            e.p("sym", str_(e)),
            e.p("name", str_(e)),
            e.p("params", e.list_type(str_(e))),
            e.p("ty", ty(e)),
            e.p("loc", loc_t(e)),
            e.p("r", cve_t(e)),
        ),
        er_str_t(e),
        body(
            e,
            e.let("fname", a(e, "sym")),
            e.let("floc", a(e, "loc")),
            e.let("mxx", in_(e, "xx", "value")),
            e.let("ret", acc(e, e.v("mxx"), a(e, "ty"), "jfn_m", "ret")),
            e.let("r", a(e, "r")),
            e.let("out", _insts_new(e)),
            e.let(
                "returns",
                and_b(
                    e,
                    e.not_(cve_ended(e, e.v("r"))),
                    e.not_(has(e, e.v("mxx"), e.v("ret"), "jvoid_m")),
                ),
            ),
            e.if_only(
                e.not_(e.v("returns")),
                _append_code(e, e.v("out"), cve_code(e, e.v("r"))),
            ),
            e.if_only(
                and_b(
                    e,
                    e.not_(cve_ended(e, e.v("r"))),
                    has(e, e.v("mxx"), e.v("ret"), "jvoid_m"),
                ),
                e.if_only(
                    cve_has(e, e.v("r")),
                    ret_m(
                        e,
                        e.eresult_err(
                            str_(e),
                            e.v("floc"),
                            e.cat(
                                e.s("function "),
                                a(e, "name"),
                                e.s(" returns void but its body yields a value"),
                            ),
                        ),
                    ),
                ),
            ),
            # A sequence falls through without a value: a function with a result returns it (`return`).
            e.if_only(
                and_b(e, e.v("returns"), e.not_(cve_has(e, e.v("r")))),
                ret_m(
                    e,
                    e.eresult_err(
                        str_(e),
                        e.v("floc"),
                        e.cat(
                            e.s("function "),
                            a(e, "name"),
                            e.s(" returns a value but its body yields none"),
                        ),
                    ),
                ),
            ),
            e.if_only(
                e.v("returns"),
                e.match_er(
                    cast_value(e, e.v("mxx"), e.v("floc"), e.v("ret"), e.v("r")),
                    "__r",
                    e.seq(
                        _append_code(e, e.v("out"), cve_code(e, e.v("__r"))),
                        push(
                            e,
                            e.v("out"),
                            _inst(
                                e,
                                e.cat(
                                    e.s("return "),
                                    _jv_expr(e, e.v("__r")),
                                    e.s(";"),
                                ),
                                e.v("floc"),
                            ),
                        ),
                    ),
                    ret_m(e, e.eresult_errs(str_(e), e.v("__r"))),
                ),
            ),
            e.let("ff", e.opt_some(loc_t(e), e.v("floc"))),
            e.let("ls", _text_new(e)),
            _add(
                e,
                e.v("ls"),
                e.cat(
                    e.s("function "),
                    e.v("fname"),
                    e.s("("),
                    e.join(a(e, "params"), ", "),
                    e.s(") {"),
                ),
                e.v("ff"),
            ),
            _lines(e, e.v("out"), e.v("ls"), "  "),
            _add(e, e.v("ls"), e.s("}"), e.v("ff")),
            push(
                e,
                in_(e, "funcs"),
                mk(
                    e,
                    "jfunc",
                    e.p("sym", e.v("fname")),
                    e.p("name", a(e, "name")),
                    e.p("text", e.v("ls")),
                    e.p("needs", tm.obj_value(e, "jneeds", e.call_m(outer(e), "needs", e.tup()))),
                ),
            ),
            e.ret(e.eresult_ok(str_(e), e.v("fname"))),
        ),
    )
    # `export({name, as})`: the module's value `name` (a minted function name, or a declared variable) is exported
    # as `as`; a module with exports renders as an ES module.
    x.append(
        e.method_impl(
            e.v("jmod"),
            "export",
            e.rec(e.p("name", str_(e)), e.p("as", str_(e))),
            e.option_type_none(),
            e.stage(
                push(
                    e,
                    in_(e, "exports"),
                    e.cat(
                        e.s("export { "),
                        a(e, "name"),
                        e.s(" as "),
                        a(e, "as"),
                        e.s(" };"),
                    ),
                )
            ),
        )
    )
    # `variable(hint)`: a module variable, declared (`let`), its minted name.
    method(
        e,
        x,
        "jmod",
        "variable",
        str_(e),
        str_(e),
        e.seq(
            e.let("vname", e.call_m(outer(e), "mint", e.v("arg"))),
            _add_plain(e, in_(e, "stmts"), e.cat(e.s("let "), e.v("vname"), e.s(";"))),
            e.ret(e.v("vname")),
        ),
    )
    x.append(
        e.method_impl(
            e.v("jmod"),
            "run",
            e.mb.types_expr(),
            e.option_type_some(er_cve_t(e)),
            # The body's lowering, its statements appended to the module's; its errors are the result's.
            e.stage(
                body(
                    e,
                    e.let(
                        "r",
                        unwrap_cve_m(
                            e,
                            e.call_m(
                                outer(e),
                                "lower",
                                e.rec(
                                    e.p("params", e.list_new(_param_t(e))),
                                    e.p("exc", e.opt_none(ty(e))),
                                    e.p("body", e.v("arg")),
                                ),
                            ),
                        ),
                    ),
                    e.let("out", _insts_new(e)),
                    _append_code(e, e.v("out"), cve_code(e, e.v("r"))),
                    _lines(e, e.v("out"), in_(e, "stmts"), ""),
                    e.ret(ok_cve(e, e.v("r"))),
                )
            ),
        )
    )
    method(
        e,
        x,
        "jmod",
        "render",
        e.rec(e.p("frames", str_(e))),
        e.call(e.mb.types_eresult(), _render_t(e)),
        body(
            e,
            # the units reachable from this module's, with the needs they came with (the other builders' module
            # statements come first: a dependency's declared variables precede the module's own); the gather's
            # errors (a dependency never implemented) are the render's
            *tm.render_gather(e, "jneeds", "jfunc", _render_t(e)),
            e.let("all", _text_new(e)),
            # A module with exports is an ES module (its scope is private already); otherwise the text is wrapped in
            # a function so its names stay out of the page's global scope.
            e.let("es", e.mb.operator_gt(e.fld(in_(e, "exports"), "len"), e.int_of(0))),
            _add_plain(e, e.v("all"), e.s('"use strict";')),
            e.if_only(e.not_(e.v("es")), _add_plain(e, e.v("all"), e.s("(() => {"))),
            # A panic's error: guarded regions rethrow it, so no catch takes it.
            _add_plain(e, e.v("all"), e.s("class Panic$ extends Error {}")),
            e.foreach(e.v("units"), "u", e.call_m(e.v("all"), "add_all", e.call_m(e.v("u"), "text", e.tup()))),
            e.foreach(
                e.v("bs"),
                "b0",
                e.if_only(
                    e.not_(e.eq(e.call_m(e.v("b0"), "id", e.tup()), in_(e, "id"))),
                    e.call_m(e.v("all"), "add_all", e.call_m(e.v("b0"), "stmts", e.tup())),
                ),
            ),
            e.call_m(e.v("all"), "add_all", in_(e, "stmts")),
            e.if_only(e.not_(e.v("es")), _add_plain(e, e.v("all"), e.s("})();"))),
            e.foreach(in_(e, "exports"), "x", _add_plain(e, e.v("all"), e.v("x"))),
            # The source map: srcmap.atz's over each line's frame (its location's, resolved here).
            e.let("lfs", e.list_new(e.call(e.mb.types_option(), int_t(e)))),
            e.foreach(
                e.call_m(e.v("all"), "locs", e.tup()),
                "ln",
                push(
                    e,
                    e.v("lfs"),
                    e.match_of(
                        e.v("ln"),
                        "l0",
                        None,
                        e.p("none", e.opt_none(int_t(e))),
                        e.p("some", e.opt_some(int_t(e), e.call_m(in_(e, "frames"), "index", e.v("l0")))),
                    ),
                ),
            ),
            e.ret(
                e.eresult_ok(
                    _render_t(e),
                    e.rec(
                        e.p("js", e.cat(e.join(e.call_m(e.v("all"), "lines", e.tup()), "\n"), e.s("\n"))),
                        e.p(
                            "map",
                            e.call_m(
                                in_(e, "frames"),
                                "map",
                                e.rec(e.p("frames", a(e, "frames")), e.p("lines", e.v("lfs"))),
                            ),
                        ),
                        e.p("frames", e.call_m(in_(e, "frames"), "render", e.tup())),
                    ),
                )
            ),
        ),
    )

    x.append(
        e.impl_interface(
            e.v("jtarget"),
            e.mb.eval_target(),
            *_exc_hooks(e),
            e.p(
                "seq",
                body(
                    e,
                    e.let("out", _insts_new(e)),
                    e.let("st", e.rec(e.p("any", e.int_of(0)))),
                    e.foreach(
                        a(e, "entries"),
                        "en",
                        e.seq(
                            _append_code(e, e.v("out"), e.v("en")),
                            e.if_only(
                                is_target_code(e, e.v("en")),
                                e.mb.set(e.fld(e.v("st"), "any"), num(e, 1)),
                            ),
                        ),
                    ),
                    e.ret(
                        e.eresult_ok(
                            code_t(e),
                            e.if_else(
                                e.eq(e.fld(e.v("st"), "any"), num(e, 1)),
                                _code_of(e, e.v("out")),
                                code_none(e, loc(e)),
                            ),
                        )
                    ),
                ),
            ),
            e.p(
                "land",
                body(
                    e,
                    e.let("out", _insts_new(e)),
                    push(e, e.v("out"), _label_inst(e, _lbl(e, a(e, "dest")), loc(e))),
                    e.if_only(
                        e.not_(e.fld(a(e, "argument"), "is_some")),
                        ret_m(e, e.eresult_ok(cve_t(e), cv_no(e, _code_of(e, e.v("out"))))),
                    ),
                    # the carried value: the landing's variable, read as the block's result type
                    e.ret(
                        e.eresult_ok(
                            cve_t(e),
                            cv_of(
                                e,
                                _code_of(e, e.v("out")),
                                _jval(e, e.fld(a(e, "argument"), "value"), _exit_var(e, a(e, "dest"))),
                            ),
                        )
                    ),
                ),
            ),
            structural_exits(e)[0],
            structural_exits(e)[1],
            # A runtime value leaving a block is carried to its landing (assigned to the landing's variable); a
            # stand-in (a global) as the value it stands for.
            tm.exit_value_hook(
                e,
                lambda cv: _is_js(e, xx(e), cv),
                lambda cv: unwrap_m(
                    e,
                    cast_value(e, xx(e), loc(e), acc(e, xx(e), cve_type(e, cv), "jtype_m", "base"), cv),
                    e.mb.types_exit_value(),
                ),
            ),
            structural_exits(e)[2],
            e.p(
                "exit",
                body(
                    e,
                    e.let("out", _insts_new(e)),
                    e.if_else(
                        e.fld(a(e, "argument"), "is_some"),
                        e.seq(
                            e.let(
                                "v",
                                unwrap_m(
                                    e,
                                    cast_value(e, xx(e), loc(e), e.fld(a(e, "argument"), "value"), a(e, "value")),
                                    code_t(e),
                                ),
                            ),
                            _append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                            push(
                                e,
                                e.v("out"),
                                _inst(
                                    e,
                                    e.cat(
                                        e.s("var "),
                                        _exit_var(e, a(e, "dest")),
                                        e.s(" = "),
                                        _jv_expr(e, e.v("v")),
                                        e.s(";"),
                                    ),
                                    loc(e),
                                ),
                            ),
                        ),
                        _append_code(e, e.v("out"), a(e, "value", "code")),
                    ),
                    push(
                        e,
                        e.v("out"),
                        _inst(
                            e,
                            e.cat(
                                e.s("break "),
                                e.call_m(in_(e, "mod"), "label_of", a(e, "dest")),
                                e.s(";"),
                            ),
                            loc(e),
                        ),
                    ),
                    e.ret(e.eresult_ok(code_t(e), _code_of(e, e.v("out")))),
                ),
            ),
            e.p("drop", target_drop_body(e)),
            # a function-level return passes through: the block exit carries the value to its landing
            e.p("return_function", body(e, e.ret(ok_cve(e, a(e, "cv"))))),
            e.p(
                "stage",
                body(
                    e,
                    e.foreach(
                        a(e, "lower_values"),
                        "__l",
                        e.if_only(
                            or_b(
                                e,
                                is_target_code(e, cve_code(e, e.v("__l"))),
                                e.not_(cve_has(e, e.v("__l"))),
                            ),
                            ret_m(
                                e,
                                err_cve(
                                    e,
                                    loc(e),
                                    "js target: a nested stage may lower constants only",
                                ),
                            ),
                        ),
                    ),
                    e.foreach(
                        a(e, "graft_values"),
                        "__g",
                        ret_m(
                            e,
                            err_cve(e, loc(e), "js target: a nested stage may not graft"),
                        ),
                    ),
                    e.let("__ls", e.list_new(e.mb.eval_value())),
                    e.foreach(
                        a(e, "lower_values"),
                        "__l",
                        e.push(e.v("__ls"), cve_value(e, e.v("__l"))),
                    ),
                    e.ret(
                        ok_cve(
                            e,
                            e.call(
                                e.eval_builtin("stage_const"),
                                e.rec(
                                    e.p("loc", loc(e)),
                                    e.p("tree", a(e, "tree")),
                                    e.p("lowers", e.v("__ls")),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            e.p("condition", body(e, e.ret(cast_value(e, xx(e), loc(e), _bool_t(e), a(e, "cv"))))),
            e.p("if", _if_hook(e)),
            e.p(
                "loop",
                body(
                    e,
                    e.let("out", _insts_new(e)),
                    push(e, e.v("out"), _inst(e, e.s("while (true) {"), loc(e))),
                    _push_indented(e, hf(e, "h_insts", cve_code(e, a(e, "body"))), e.dstr(""), "  "),
                    push(e, e.v("out"), _inst(e, e.s("}"), loc(e))),
                    e.ret(
                        ok_cve(
                            e,
                            e.call(
                                e.eval_builtin("codevalue_control_ended"),
                                _code_of(e, e.v("out")),
                            ),
                        )
                    ),
                ),
            ),
            e.p("match", _match_hook(e)),
        )
    )

    _num_types(e, x)
    _scalar_types(e, x)
    _any_type(e, x)
    _host_type_fns(e, x)
    _callable_type(e, x, "jt_fn", "js function", "jfn_m", False)
    _callable_type(e, x, "jt_ctor", "js constructor", "jctor_m", True)
    _global_type(e, x)
    _fdep_type(e, x)
    _ddep_type(e, x)
    _array_at_type(e, x)
    _cursor_type(e, x)
    _array_type(e, x)
    _record_type(e, x)
    _method_type(e, x)
    _object_type(e, x)
    _union_type(e, x)
    _tagged_type(e, x)
    _variant_type(e, x)
    _mref_type(e, x)
    _impl_type(e, x)
    _inew_type(e, x)
    _raise_types(e, x)

    for kind in TYPE_KINDS:
        _definition_fn(e, x, kind)
    x.append(e.let("js_b", e.def_func(e.v("d"), "js")))
    x.append(
        e.func_impl(
            e.v("js_b"),
            e.tup(),
            e.option_type_some(t(e, "jmod")),
            e.mb.opt_none_type(),
            e.stage(
                e.seq(
                    *_mod_new_stmts(e, tm.fresh_unique(e)),
                    e.ret(e.v("m")),
                )
            ),
        )
    )
    x.append(e.finish(e.v("d")))
    defs = []
    defs.append(e.p("new", e.fld(e.v("js_b"), "func")))
    defs.append(e.p("mod_t", t(e, "jmod")))
    for obj in [
        "jthrow",
        "jpanic",
        "jt_number",
        "jt_bigint",
        "jt_bool",
        "jt_string",
        "jt_null",
        "jt_undefined",
        "jt_void",
        "jt_any",
        "jglobal",
        "jt_fn",
        "jt_ctor",
    ]:
        defs.append(e.p(obj + "_new", e.fld(e.v(obj), "new")))
    for name in DEP_FNS:
        defs.append(e.p("c_" + name, e.v("c_" + name)))
    for kind in TYPE_KINDS:
        defs.append(e.p(kind, e.fld(e.v(kind + "_b"), "func")))
    defs.append(e.p("any_cast", e.fld(e.v("any_cast_b"), "func")))
    for name in HOST_TYPE_FNS:
        defs.append(e.p(name, e.v(name)))
    x.append(e.ret(e.rec(*defs)))

    # The type objects and hooks are made at the stage above: lowered, their constructors (callable types) are the
    # functions this host-facing level calls (`lty`, `mk_arg`); at one level a constructor is a type, not callable.
    y = []
    y.append(e.let("k", e.lower(e.mb.seq(x))))
    exported = []
    for name, obj in [
        ("number", "jt_number"),
        ("bigint", "jt_bigint"),
        ("bool", "jt_bool"),
        ("string", "jt_string"),
        ("null", "jt_null"),
        ("undefined", "jt_undefined"),
        ("void", "jt_void"),
        ("any", "jt_any"),
    ]:
        exported.append(name)
        y.append(e.let(name, e.mb.as_(e.call(e.fld(e.v("k"), obj + "_new"), e.tup()), ty(e))))
    # `throw`/`panic`: callable types, as their lowering wrappers (function values once lowered into a body).
    for name, obj in [("throw", "jthrow"), ("panic", "jpanic")]:
        exported.append(name)
        y.append(e.let(name, tm.lower_wrap(e, e.call(e.fld(e.v("k"), obj + "_new"), e.tup()))))
    exported.extend(JGFN_KINDS)
    for kind in TYPE_KINDS:
        y.append(e.let(kind, e.fld(e.v("k"), kind)))
    exported.append("any_cast")
    y.append(e.let("any_cast", e.fld(e.v("k"), "any_cast")))
    for name in HOST_TYPE_FNS:
        exported.append(name)
        y.append(e.let(name, e.fld(e.v("k"), name)))
    for name in DEP_FNS:
        exported.append(name)
        y.append(e.let(name, e.fld(e.v("k"), "c_" + name)))
    y.append(e.let("d", e.define()))
    y.append(e.option_type_let())
    y.append(e.let("mod_o", e.def_object(e.v("d"), "js module")))
    y.append(e.object_impl(e.v("mod_o"), e.rec(e.p("m", e.fld(e.v("k"), "mod_t")))))
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "render",
            e.rec(e.p("frames", str_(e))),
            # the assembly's eresult as the builder's: a method has no exception channel, so module-level code, which
            # may throw, unwraps it (`target_mb.module_must`)
            e.option_type_some(e.call(e.mb.types_eresult(), _render_t(e))),
            e.stage(e.call_m(in_(e, "m"), "render", e.v("arg"))),
        )
    )
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "m",
            e.tup(),
            e.option_type_some(e.fld(e.v("k"), "mod_t")),
            e.stage(in_(e, "m")),
        )
    )
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "run",
            e.mb.types_expr(),
            e.option_type_some(er_cve_t(e)),
            e.stage(e.call_m(in_(e, "m"), "run", e.v("arg"))),
        )
    )
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "export",
            e.rec(e.p("name", str_(e)), e.p("as", str_(e))),
            e.option_type_none(),
            e.stage(e.call_m(in_(e, "m"), "export", e.v("arg"))),
        )
    )
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "fresh",
            e.tup(),
            e.option_type_some(str_(e)),
            e.stage(e.call_m(in_(e, "m"), "fresh", e.tup())),
        )
    )
    _declaration_fns(e, y)
    y.append(e.let("js_b", e.def_func(e.v("d"), "js")))
    y.append(
        e.func_impl(
            e.v("js_b"),
            e.tup(),
            e.option_type_some(e.fld(e.v("mod_o"), "type")),
            e.mb.opt_none_type(),
            e.stage(
                mk_arg(
                    e,
                    "mod_o",
                    e.rec(e.p("m", e.call(e.fld(e.lower_v("k"), "new"), e.tup()))),
                )
            ),
        )
    )
    y.append(e.finish(e.v("d")))
    ydefs = []
    ydefs.append(e.p("new", e.fld(e.v("js_b"), "func")))
    ydefs.append(e.p("mod_t", e.fld(e.v("mod_o"), "type")))
    for name in exported:
        ydefs.append(e.p(name, e.v(name)))
    y.append(e.ret(e.rec(*ydefs)))

    top = []
    top.append(e.let("k", e.lower(e.mb.seq(y))))
    for prefix, js_name in TYPED_ARRAY_EXPORTS.values():
        _typed_array(e, top, prefix, js_name)
    exports = []
    for name in ["new", "mod_t"]:
        exports.append(e.p(name, e.fld(e.v("k"), name)))
    for name in exported:
        exports.append(e.p(name, e.fld(e.v("k"), name)))
    for export, (prefix, _) in TYPED_ARRAY_EXPORTS.items():
        exports.append(e.p(export, e.rec(e.p("type", e.v(prefix + "_t")), e.p("new", e.v(prefix + "_new")))))
    top.append(e.ret(e.rec(*exports)))
    return top


# The typed arrays the module exports (`_typed_array`): export name -> (binding prefix, ES constructor).
TYPED_ARRAY_EXPORTS = {"uint8array": ("u8", "Uint8Array"), "int32array": ("i32", "Int32Array")}


def _typed_array(e, top, prefix, js_name):
    """`uint8array`/`int32array`: ES's `Uint8Array`/`Int32Array` (`js_name`), `{type, new}` (bound as
    `<prefix>_t`, `<prefix>_new`): an indexed object (`b.at(i)` the place `b[i]`, an element's assignment wrapping to
    the element type's range as js's does) with `length`, `subarray((start, end))` (a view of the same elements) and
    `set((src, offset))` (copies `src` in at `offset`); `new(n)` makes one of `n` zero elements. Declared with this
    module's own factories, as a module using it would."""
    number = e.fld(e.v("k"), "number")

    def jsk(kind, *fields):
        return e.call(e.fld(e.v("k"), kind), e.rec(*fields))

    def fn_t(params, ret):
        return jsk("fn", e.p("params", e.tup(*params)), e.p("ret", ret))

    top.append(e.let(prefix + "_t", jsk("object", e.p("name", e.s(js_name)))))
    top.append(
        jsk(
            "members",
            e.p("object", e.v(prefix + "_t")),
            e.p("fields", e.rec(e.p("length", number))),
            e.p(
                "methods",
                e.rec(
                    e.p("subarray", fn_t([number, number], e.v(prefix + "_t"))),
                    e.p("set", fn_t([e.v(prefix + "_t"), number], e.fld(e.v("k"), "void"))),
                ),
            ),
        )
    )
    top.append(jsk("index", e.p("object", e.v(prefix + "_t")), e.p("elem", number)))
    top.append(
        e.let(
            prefix + "_new",
            e.call(
                e.fld(e.v("k"), "global_fn"),
                e.rec(
                    e.p("name", e.s(js_name)),
                    e.p("ty", jsk("ctor", e.p("params", e.tup(number)), e.p("ret", e.v(prefix + "_t")))),
                ),
            ),
        )
    )
