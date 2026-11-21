"""Helpers shared by the target ecosystem modules (llvm, wat, wasi, js, glsl, webidl, ...)."""

from . import fails
from . import fails as fails_mod
from collections import namedtuple
from dataclasses import dataclass

from .eco_mb import p


def ty(e):
    return e.mb.eval_type()


def str_(e):
    return e.mb.types_string()


def int_t(e):
    return e.mb.types_int()


def bool_t(e):
    return e.mb.types_bool()


def cve_t(e):
    return e.mb.types_cve()


def code_t(e):
    return e.mb.types_code()


def const_eval_in(e, xx_, loc_, staged):
    return e.call(e.mb.eval_const_eval(), e.rec(p("xx", xx_), p("loc", loc_), p("staged", staged)))


def host_cve(e, staged):
    return must_ok(e, const_eval_in(e, xx(e), loc(e), staged))


def str_cve(e, str_expr):
    return host_cve(e, e.stage(e.lower(str_expr)))


def graft(e, cv):
    return e.mb.graft(cv)


def key_str(e, key):
    """The canonical text of the constkey `key`, for messages and descriptions."""
    return e.call(e.eval_builtin("constkey_canonical"), key)


def keys_joined(e, keys, sep):
    """The canonical texts of the constkeys `keys` joined by `sep`, for messages and descriptions."""
    return e.mb.labeled(
        "__kj",
        e.seq(
            e.let("__kjt", e.list_new(str_(e))),
            e.foreach(keys, "__kjk", push(e, e.v("__kjt"), key_str(e, e.v("__kjk")))),
            e.mb.return_to("__kj", e.join(e.v("__kjt"), sep)),
        ),
    )


def sys_raw(e, value, key):
    """`value.[raw_key]()`: the plain under of a reference to an owned thing (destructor-sys.atz's `raw` field, by
    its key `key`, an expression for destructor-sys's `raw_key` at the use's level): sys layers only."""
    return e.call(e.mb.field(value, key), e.tup())


def sys_forget(e, value, key):
    """`value.[forget_key]()`: an owned binding's plain under value, the binding marked moved (destructor-sys.atz's
    `forget` field, by its key `key`, an expression for destructor-sys's `forget_key`): sys layers only."""
    return e.call(e.mb.field(value, key), e.tup())


def sys_unchecked(e, lifetimes, borrow_t):
    """Host expression: the unchecked type over the borrow type `borrow_t` (lifetimes-sys.atz's `lbun`, `lifetimes`
    an expression for the imported lifetimes-sys module): casting a plain value of the borrow's under type (one that
    does not drop) to it yields the borrow as a fresh root. Sys layers only: a pointer a foreign library hands out."""
    return e.mb.as_(e.call(e.fld(lifetimes, "lbun_new"), e.rec(p("lb", borrow_t))), e.mb.eval_type())


def key_eq(e, key, name):
    """Whether the constkey `key` is the string key `name` (constkey equality)."""
    return e.eq(key, e.mb.as_(e.s(name), e.mb.types_constkey()))


def key_name(e, key, fail, msg):
    """The string the constkey `key` is (a declaration's key names something outside: a host member, a variant
    tag); any other kind of key leaves by `fail(msg)`."""
    return e.match_of(
        e.call(e.eval_builtin("constkey_str"), key),
        "__kn",
        None,
        p("some", e.v("__kn")),
        p("none", fail(msg)),
    )


def member_index(e, keys, key):
    """Host expression: the position of the constkey `key` among the keys `keys`, or -1."""
    return e.mb.labeled(
        "__mx",
        e.seq(
            count_let(e, "__mxn"),
            e.foreach(
                keys,
                "__mxk",
                e.seq(
                    e.if_only(e.eq(e.v("__mxk"), key), e.mb.return_to("__mx", e.fld(e.v("__mxn"), "v"))),
                    e.incr(e.fld(e.v("__mxn"), "v")),
                ),
            ),
            e.mb.return_to("__mx", e.int_of(-1)),
        ),
    )


def member_type(e, keys, elems, key):
    """Host expression: an option of the type of the member `key` (a constkey) of the parallel lists `keys` and
    `elems` (the members' types, in the same order)."""
    return e.mb.labeled(
        "__mt",
        e.seq(
            zip_lists(
                e,
                keys,
                elems,
                "__mtk",
                "__mtt",
                ty(e),
                e.if_only(e.eq(e.v("__mtk"), key), e.mb.return_to("__mt", e.opt_some(ty(e), e.v("__mtt")))),
            ),
            e.mb.return_to("__mt", e.opt_none(ty(e))),
        ),
    )


def member_types(e, keys, elems):
    """Host expression: the types of the parallel lists `keys` and `elems` by key (a record aspect's
    `field_types`)."""
    return e.mb.labeled(
        "__mts",
        e.seq(
            e.let("__mtsm", e.map_new(e.mb.types_constkey(), ty(e))),
            zip_lists(
                e,
                keys,
                elems,
                "__mtsk",
                "__mtst",
                ty(e),
                e.call_m(e.v("__mtsm"), "put", e.tup(e.v("__mtsk"), e.v("__mtst"))),
            ),
            e.mb.return_to("__mts", e.v("__mtsm")),
        ),
    )


def member_find_t(e, elem_t):
    """The result type of `member_find` over members of `elem_t`: the position `at` and the member `m`."""
    return e.rec(p("at", int_t(e)), p("m", elem_t))


def member_find(e, members, elem_t, key_of, key):
    """Host expression: an option of `{at, m}`, the position and the member of `members` (a list of `elem_t`) whose
    key `key_of(member)` (a constkey) is `key`."""
    out_t = member_find_t(e, elem_t)
    return e.mb.labeled(
        "__mf",
        e.seq(
            count_let(e, "__mfn"),
            e.foreach(
                members,
                "__mfm",
                e.seq(
                    e.if_only(
                        e.eq(key_of(e.v("__mfm")), key),
                        e.mb.return_to(
                            "__mf",
                            e.opt_some(out_t, e.rec(p("at", e.fld(e.v("__mfn"), "v")), p("m", e.v("__mfm")))),
                        ),
                    ),
                    e.incr(e.fld(e.v("__mfn"), "v")),
                ),
            ),
            e.mb.return_to("__mf", e.opt_none(out_t)),
        ),
    )


def any_of(e, list_, var, cond, lbl):
    """Whether an element of `list_` (bound to `var`) satisfies `cond` (a valued block labeled `lbl`)."""
    return e.mb.labeled(
        lbl,
        e.seq(
            e.foreach(list_, var, e.if_only(cond, e.mb.return_to(lbl, e.mb.as_(e.b(True), bool_t(e))))),
            e.mb.return_to(lbl, e.mb.as_(e.b(False), bool_t(e))),
        ),
    )


def keys_equal(e, la, lb):
    """Host expression: whether the constkey lists `la` and `lb` are equal (same keys in the same order)."""
    return e.mb.labeled(
        "__ke",
        e.seq(
            count_let(e, "__kea"),
            count_loop(e, "__kea", la),
            count_let(e, "__keb"),
            count_loop(e, "__keb", lb),
            e.if_only(
                e.not_(e.eq(e.fld(e.v("__kea"), "v"), e.fld(e.v("__keb"), "v"))),
                e.mb.return_to("__ke", dfalse(e)),
            ),
            zip_lists(
                e,
                la,
                lb,
                "__kex",
                "__key",
                e.mb.types_constkey(),
                e.if_only(
                    e.not_(e.eq(e.v("__kex"), e.v("__key"))),
                    e.mb.return_to("__ke", dfalse(e)),
                ),
            ),
            e.mb.return_to("__ke", dtrue(e)),
        ),
    )


def ty_desc(e, ty_):
    return bim0(e, e.mb.eval_type(), "desc", ty_)


def round_up(e, n, al):
    """`n` rounded up to a multiple of `al` (host ints)."""
    return e.mb.operator_mul(
        e.mb.operator_div(e.mb.operator_add(n, e.mb.operator_sub(al, e.int_of(1))), al),
        al,
    )


def aggregate_layout_impls(e, x, obj, elems_expr):
    """Implements values.atz's `size_i` and `align_i` for the aggregate type object `obj` over the component types
    `elems_expr`: each component at a multiple of its alignment, the whole padded to the largest (its alignment), as
    C lays out a struct. The method's argument is the context; a component without a size or alignment panics.
    """

    def walk(result):
        return e.seq(
            e.let("__off", e.rec(p("v", e.int_of(0)))),
            e.let("__al", e.rec(p("v", e.int_of(1)))),
            e.foreach(
                elems_expr,
                "__et",
                e.seq(
                    e.let(
                        "__sk",
                        lookup(
                            e,
                            e.v("arg"),
                            e.v("__et"),
                            e.lower(e.fld(e.v("values"), "size_i")),
                        ),
                    ),
                    e.let(
                        "__ak",
                        lookup(
                            e,
                            e.v("arg"),
                            e.v("__et"),
                            e.lower(e.fld(e.v("values"), "align_i")),
                        ),
                    ),
                    e.if_only(
                        e.not_(
                            and_b(
                                e,
                                e.fld(e.v("__sk"), "is_some"),
                                e.fld(e.v("__ak"), "is_some"),
                            )
                        ),
                        e.mb.panic(
                            e.cat(
                                e.s("tuple component "),
                                ty_desc(e, e.v("__et")),
                                e.s(" has no size or alignment"),
                            )
                        ),
                    ),
                    e.let(
                        "__ea",
                        bim(
                            e,
                            e.lower(e.fld(e.v("values"), "align_i")),
                            "align",
                            e.fld(e.v("__ak"), "value"),
                            e.v("arg"),
                        ),
                    ),
                    e.let(
                        "__es",
                        bim(
                            e,
                            e.lower(e.fld(e.v("values"), "size_i")),
                            "size",
                            e.fld(e.v("__sk"), "value"),
                            e.v("arg"),
                        ),
                    ),
                    e.mb.set(
                        e.fld(e.v("__off"), "v"),
                        e.mb.operator_add(
                            round_up(e, e.fld(e.v("__off"), "v"), e.v("__ea")),
                            e.v("__es"),
                        ),
                    ),
                    e.if_only(
                        e.mb.operator_gt(e.v("__ea"), e.fld(e.v("__al"), "v")),
                        e.mb.set(e.fld(e.v("__al"), "v"), e.v("__ea")),
                    ),
                ),
            ),
            e.ret(result),
        )

    x.append(
        e.impl_interface(
            e.v(obj),
            e.fld(e.v("values"), "size_i"),
            p(
                "size",
                walk(round_up(e, e.fld(e.v("__off"), "v"), e.fld(e.v("__al"), "v"))),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v(obj),
            e.fld(e.v("values"), "align_i"),
            p("align", walk(e.fld(e.v("__al"), "v"))),
        )
    )


def short_circuit_body(e, which, bit_body):
    """The body of an integer type's `and`/`or` operator: on the 1-bit type (the targets' boolean: what
    comparisons yield and `if` reads) the operation short-circuits, staged as an `if` in the caller's context so the
    right operand's code runs only when the left one does not decide (`a and b` = `if a { b } else { false }`, `a
    or b` = `if a { true } else { b }`); a wider integer keeps its bit operation `bit_body`.
    """
    one_bit = e.lower(outer(e))
    if which == "and":
        staged = e.if_else(
            graft(e, a(e, "base")),
            graft(e, a(e, "reference")),
            e.mb.as_(e.b(False), one_bit),
        )
    else:
        staged = e.if_else(
            graft(e, a(e, "base")),
            e.mb.as_(e.b(True), one_bit),
            graft(e, a(e, "reference")),
        )
    return e.if_else(
        e.eq(in_(e, "bits"), e.int_of(1)),
        ok_cve(e, unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), e.stage(staged)))),
        bit_body,
    )


def count_let(e, counter):
    return e.let(counter, e.rec(p("v", e.int_of(0))))


def count_loop(e, counter, list_):
    return e.foreach(list_, "_", e.incr(e.fld(e.v(counter), "v")))


def xx_t(e):
    return e.types_expr_context()


def loc_t(e):
    return e.types_loc()


def lv(e, name):
    return e.lower_v(name)


def t(e, obj):
    return e.fld(e.v(obj), "type")


def drop_i(e):
    """values.atz's drop aspect (`drop_i`) in a body staged one level below a module that binds it
    (`bind_value_aspects`); the module itself reads `e.v("drop_i")`."""
    return lv(e, "drop_i")


def drop_id(e):
    """The id of values.atz's drop aspect, for a type's aspect dispatch (as `drop_i`)."""
    return lv(e, "drop_id")


def elem_i(e):
    """values.atz's element aspect (`elem_i`), as `drop_i`."""
    return lv(e, "elem_i")


def elem_id(e):
    """The id of values.atz's element aspect, as `drop_id`."""
    return lv(e, "elem_id")


def bind_value_aspects(e, out, values="values"):
    """Module statements binding values.atz's drop and element aspects and their ids (`drop_i`, `drop_id`,
    `elem_i`, `elem_id`) from the imported values module bound as `values`."""
    for n in ["drop_i", "drop_id", "elem_i", "elem_id"]:
        out.append(e.let(n, e.fld(e.v(values), n)))


def up(e, expr, depth):
    """`expr` lowered `depth` times (a module binding reached from code `depth` stages below it)."""
    for _ in range(depth):
        expr = e.lower(expr)
    return expr


def fn_type_of(e, lib, params, ret):
    """`lib.h_fn({params, ret})` in host code, for a target module `lib` (an expression at the right depth) and
    host type expressions."""
    return e.call(
        e.fld(lib, "h_fn"),
        e.rec(p("params", e.list_new(e.mb.eval_type(), *params)), p("ret", ret)),
    )


def lty(e, obj, arg):
    """An instance of the lowered type object `obj` (made by `k.<obj>_new(arg)`) as a type."""
    return e.mb.as_(e.call(e.fld(e.v("k"), obj + "_new"), arg), ty(e))


def lt(e, obj):
    return e.lower(t(e, obj))


def mk(e, obj, *fields):
    return e.call(e.lower(e.fld(e.v(obj), "new")), e.rec(*fields))


def mk_arg(e, obj, arg):
    return e.call(e.lower(e.fld(e.v(obj), "new")), arg)


def hf(e, fn, arg):
    return e.call(e.lower_v(fn), arg)


def hf_rec(e, fn, *fields):
    return hf(e, fn, e.rec(*fields))


def im0(e, iface, method, recv):
    """Calls the zero-argument method `method` of the lowered interface `iface` on `recv`."""
    return e.pipe(recv, e.fld(lt(e, iface), method), e.tup())


def bim(e, iface, method, recv, arg):
    """Calls `method` of the interface type `iface` on `recv` with `arg` (a tuple, record or single value)."""
    return e.pipe(recv, e.fld(iface, method), arg)


def bim0(e, iface, method, recv):
    return e.pipe(recv, e.fld(iface, method), e.tup())


def lookup(e, xx_, typ, iface_type):
    return e.call(e.mb.eval_aspect_lookup(), e.tup(typ, iface_type, xx_))


def has(e, xx_, typ, iface):
    return e.fld(lookup(e, xx_, typ, lt(e, iface)), "is_some")


def asp(e, xx_, typ, iface):
    return e.fld(lookup(e, xx_, typ, lt(e, iface)), "value")


def has_b(e, xx_, typ, iface_type):
    return e.fld(lookup(e, xx_, typ, iface_type), "is_some")


def acc(e, xx_, typ, iface, method):
    return im0(e, iface, method, asp(e, xx_, typ, iface))


def cve_value(e, cve_tp):
    return e.fld(e.call(e.fld(cve_tp, "value"), e.tup()), "value")


def cve_has(e, cve_tp):
    return e.fld(e.call(e.fld(cve_tp, "value"), e.tup()), "is_some")


def cve_ended(e, cve_tp):
    return e.call(e.fld(cve_tp, "control_ended"), e.tup())


def cve_code(e, cve_tp):
    return e.fld(cve_tp, "code")


def cve_type(e, cve_tp):
    return e.pipe(cve_value(e, cve_tp), e.fld(e.mb.eval_value(), "type"), e.tup())


def cast_value(e, xx_, loc_, typ, cv):
    return e.call(
        e.eval_builtin("cast_value"),
        e.rec(p("xx", xx_), p("loc", loc_), p("type", typ), p("cv", cv)),
    )


def code_none(e, loc_):
    return e.call(e.eval_builtin("code_none"), loc_)


def cv_of(e, code_tp, value):
    return e.call(e.mb.eval_codevalue(), e.rec(p("code", code_tp), p("value", value)))


def cv_no(e, code_tp):
    return e.call(e.eval_builtin("codevalue_no_value"), code_tp)


def ok_cve(e, v):
    return e.eresult_ok(e.mb.types_cve(), v)


def err_cve(e, loc_, msg):
    """`msg`: expr or plain string."""
    if isinstance(msg, str):
        msg = e.s(msg)
    return e.eresult_err(e.mb.types_cve(), loc_, msg)


def errs_t(e):
    return e.list_type(e.mb.builtin("types", "expr_err"))


def as_er(e, expr, result_type):
    """`expr` (a `result_type` value whose failures, `fail_err`/`must_ok`/failing host function calls, leave it) as an
    `eresult(result_type)` (resolved by `fails`)."""
    return e.mb._node(fails.BOUNDARY, {"expr": expr, "result_type": result_type})


def fail_errs(e, errs):
    """Leaves the enclosing failing host function or `as_er` with the compile errors `errs`."""
    return e.mb._node(fails.FAIL, errs)


def must_ok(e, res):
    """The `ok` of the eresult `res`; its errors leave the enclosing failing host function or `as_er`."""
    return e.match_er(res, "__r", e.v("__r"), fail_errs(e, e.v("__r")))


def fail_if_any(e, c):
    """Leaves the enclosing failing host function or `as_er` with the errors of the errs.atz collector `c`, if any."""
    return e.if_only(e.not_(e.eq(e.fld(c, "len"), e.int_of(0))), fail_errs(e, c))


def errs_fn(e, name):
    """errs.atz's `name` (the module binds `errs`) from a host function body, one stage below the module."""
    return e.lower(e.fld(e.v("errs"), name))


def deferred(e, *items, c="__ec"):
    """Statements binding each `(name, expr, type)` of `items` (independent failing computations, in a failing host
    function or `as_er`) to its value: every one runs first, its errors gathered by an errs.atz collector `c`, and
    when any failed the enclosing function or boundary leaves with all their errors."""
    out = [e.let(c, e.call(errs_fn(e, "collector"), e.tup()))]
    for name, expr, type_ in items:
        out.append(e.let(name + "__r", as_er(e, expr, type_)))
        out.append(e.call(errs_fn(e, "add"), e.tup(e.v(c), e.v(name + "__r"))))
    out.append(fail_if_any(e, e.v(c)))
    for name, _, _ in items:
        out.append(e.let(name, must_ok(e, e.v(name + "__r"))))
    return out


def deferred_m(e, ret_inner, *items, c="__ec"):
    """`deferred` for a method body returning an eresult of `ret_inner` (no exception to throw): each `(name, res)`
    of `items` (independent eresult(cve) results) is computed first and its errors gathered; when any failed the
    method returns all their errors, else each `name` is bound to its value."""
    out = [e.let(c, e.call(errs_fn(e, "collector"), e.tup()))]
    for name, res in items:
        out.append(e.let(name + "__r", res))
        out.append(e.call(errs_fn(e, "add"), e.tup(e.v(c), e.v(name + "__r"))))
    out.append(
        e.if_only(
            e.not_(e.eq(e.fld(e.v(c), "len"), e.int_of(0))),
            ret_m(e, e.eresult_errs(ret_inner, e.v(c))),
        )
    )
    for name, _ in items:
        out.append(e.let(name, unwrap_m(e, e.v(name + "__r"), ret_inner)))
    return out


def cast_parts_deferred(e, operand, push_value):
    """Statements of a register target's `h_cast_parts` (in a host function declaring `list(expr_err)`, binding
    `out`, `own` and `held`): each part of `parts` converted to its slot's type (a held part cast as a value, a slot
    part made an operand by `operand(type, cv)`), all of them before any is read, so every part's errors are
    thrown together; then their code appended in order and each slot part's value taken by the composite
    (`taken_whole`) and given to `push_value(cv)`."""
    key = e.fld(e.v("en"), "key")
    return [
        e.let("__ec", e.call(errs_fn(e, "collector"), e.tup())),
        e.let("__pr", e.map_new(e.mb.types_constkey(), er_cve_t(e))),
        e.foreach(
            e.v("own"),
            "en",
            e.seq(
                e.let(
                    "__r",
                    as_er(
                        e,
                        e.mb.labeled(
                            "__pc",
                            e.seq(
                                e.let("part", must_ok(e, e.call_m(a(e, "parts"), "get", key))),
                                e.mb.return_to(
                                    "__pc",
                                    e.if_else(
                                        e.call_m(e.v("held"), "has", key),
                                        must_ok(
                                            e,
                                            cast_value(
                                                e, a(e, "xx"), a(e, "loc"), e.fld(e.v("en"), "value"), e.v("part")
                                            ),
                                        ),
                                        operand(e.fld(e.v("en"), "value"), e.v("part")),
                                    ),
                                ),
                            ),
                        ),
                        cve_t(e),
                    ),
                ),
                e.call(errs_fn(e, "add"), e.tup(e.v("__ec"), e.v("__r"))),
                e.call_m(e.v("__pr"), "put", e.tup(key, e.v("__r"))),
            ),
        ),
        fail_if_any(e, e.v("__ec")),
        e.foreach(
            e.v("own"),
            "en",
            e.seq(
                e.let("v", must_ok(e, e.call_m(e.v("__pr"), "get", key))),
                append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                e.if_only(
                    e.not_(e.call_m(e.v("held"), "has", key)),
                    e.seq(*taken_whole(e, e.v("v"), lambda errs: fail_errs(e, errs)), push_value(e.v("v"))),
                ),
            ),
        ),
    ]


def _err_out(e, loc_, msg, out):
    """The error `msg` (expr or plain string) at `loc_` as a compile-error list, given to `out` (a function of the
    list's expression)."""
    if isinstance(msg, str):
        msg = e.s(msg)
    return e.match_er(err_cve(e, loc_, msg), "__x", e.mb.panic(e.s("unreachable")), out(e.v("__x")))


def fail_err(e, loc_, msg):
    """Leaves the enclosing failing host function or `as_er` with the compile error `msg` (expr or plain string)."""
    return _err_out(e, loc_, msg, lambda errs: fail_errs(e, errs))


def module_fail(e, loc_, msg):
    """Throws the compile error `msg` (expr or plain string) from module-level code: the module's top level, and the
    definition functions it calls (`fn_module_throws`), declare `list(expr_err)`; the module's evaluation reports
    what reaches it as its compile errors."""
    return _err_out(e, loc_, msg, e.mb.throw_)


def module_must(e, res):
    """The `ok` of the eresult `res` in module-level code (see `module_fail`); its errors are thrown."""
    return e.match_er(res, "__r", e.v("__r"), e.mb.throw_(e.v("__r")))


def lib_call_m(e, lib, fn, *fields):
    """In a method body returning an eresult(cve): the value of the failing host function `fn` of the imported module
    bound as `lib`, called with `{xx, loc, fields...}`; its errors return from the method."""
    return unwrap_cve_m(e, e.call(e.lower(e.fld(e.v(lib), fn)), e.rec(p("xx", xx(e)), p("loc", loc(e)), *fields)))


def fn_module_throws(e, name):
    """The host function `name` is a definition function called by module-level code: it throws `list(expr_err)`
    (`module_fail`, `module_must`) to the module's top level."""
    e.fn_sigs[name][2] = e.option_type_some(errs_t(e))


def xx(e):
    return e.fld(e.v("arg"), "xx")


def scope_body(e):
    """The identity of the function body the hook's context is in (`eval.scope_body`): one per body, kept by its
    branches."""
    return e.call(e.eval_builtin("scope_body"), xx(e))


def loc(e):
    return e.fld(e.v("arg"), "loc")


def a(e, *keys):
    return e.fld(e.v("arg"), *keys)


def in_(e, *keys):
    return e.fld(e.v("inner"), *keys)


def outer(e):
    return e.v("outer")


def reinterpret(e, value, obj):
    return e.call(e.mb.must_reinterpret(), e.tup(value, lt(e, obj)))


def push(e, list_, element):
    return e.push(list_, element)


def ustr(e, ubytes_, what):
    """The string of json-dynamic.atz's unsigned bytes `ubytes_` (a key's or a string's), each byte wrapped back; not
    UTF-8 panics (`what`: the module's name)."""
    return e.seq(
        e.let("__sb", e.list_new(e.mb.types_byte())),
        e.foreach(ubytes_, "__ub", e.push(e.v("__sb"), e.call_m(e.v("__ub"), "wrap", e.mb.types_byte()))),
        e.ret(
            e.match_of(
                e.call(e.eval_builtin("str_from_utf8"), e.v("__sb")),
                "__s",
                None,
                p("some", e.v("__s")),
                p("none", e.mb.panic(e.s(what + ": a JSON text is not UTF-8"))),
            )
        ),
    )


def ubytes(e, signed):
    """The host bytes `signed` (a `list(byte)`, as `str_utf8` and a file's `read` give them) as a `list(ubyte)`,
    each byte wrapped."""
    ubyte = e.mb.builtin("types", "ubyte")
    return e.mb.labeled(
        "ubytes",
        e.seq(
            e.let("__ub", e.list_new(ubyte)),
            e.foreach(
                signed,
                "__sb",
                push(e, e.v("__ub"), e.call_m(e.v("__sb"), "wrap", ubyte)),
            ),
            e.mb.return_to("ubytes", e.v("__ub")),
        ),
    )


def dfalse(e):
    return e.mb.as_(e.b(False), bool_t(e))


def dtrue(e):
    return e.mb.as_(e.b(True), bool_t(e))


def is_const(e, xx_, typ):
    """Whether `typ` is a numeric constant's type: an integer (`eval.aspect_int`) or a float (`eval.aspect_float_const`;
    every number literal is one)."""
    return or_b(
        e,
        has_b(e, xx_, typ, e.mb.eval_aspect_int()),
        has_b(e, xx_, typ, e.mb.eval_aspect_float_const()),
    )


def const_int(e, cv, bind, fail_stmt):
    """Host statements binding `bind` to the host integer of the constant code value `cv`: an integer constant's
    value, or a float constant's truncation to int (a number literal is a float constant); another type leaves by
    `fail_stmt`."""
    return [
        e.let(bind + "_ik", lookup(e, xx(e), cve_type(e, cv), e.mb.eval_aspect_int())),
        e.let(
            bind + "_fk",
            lookup(e, xx(e), cve_type(e, cv), e.mb.eval_aspect_float_const()),
        ),
        e.if_only(
            e.not_(
                or_b(
                    e,
                    e.fld(e.v(bind + "_ik"), "is_some"),
                    e.fld(e.v(bind + "_fk"), "is_some"),
                )
            ),
            fail_stmt,
        ),
        e.let(
            bind,
            e.if_else(
                e.fld(e.v(bind + "_ik"), "is_some"),
                e.call_m(
                    bim(
                        e,
                        e.mb.eval_aspect_int(),
                        "get",
                        e.fld(e.v(bind + "_ik"), "value"),
                        cve_value(e, cv),
                    ),
                    "wrap",
                    int_t(e),
                ),
                e.call_m(
                    bim(
                        e,
                        e.mb.eval_aspect_float_const(),
                        "get",
                        e.fld(e.v(bind + "_fk"), "value"),
                        cve_value(e, cv),
                    ),
                    "trunc",
                    int_t(e),
                ),
            ),
        ),
    ]


def is_equal(e, xx_, self_, other):
    return bim(e, e.mb.eval_type(), "is_equal", self_, e.rec(p("xx", xx_), p("other", other)))


def type_aspect(e, xx_, self_, key):
    return bim(e, e.mb.eval_type(), "aspect", self_, e.rec(p("xx", xx_), p("key", key)))


def wrapper_data(e, wrapper):
    """The host data of the lowering wrapper `wrapper` (a `lower_wrap` value: a constant object over a
    `types.lower_empty`), as that type: what a host map or list typed `types.lower_empty` holds.
    """
    return e.call(
        e.mb.must_reinterpret(),
        e.tup(
            e.fld(e.call(e.mb.must_reinterpret(), e.tup(wrapper, voc_t(e))), "data"),
            e.mb.types_lower_empty(),
        ),
    )


def reinterpret_opt(e, value, type_, name):
    """Host expression: `value` reinterpreted as `type_`, an option (none when it is of another kind)."""
    return e.match_er(
        e.call(e.mb.reinterpret(), e.tup(loc(e), value, type_)), name, e.opt_some(type_, e.v(name)), e.opt_none(type_)
    )


def const_arg(e, label, cv, spec, bind, shown=None, fail=None):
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
    fail = fail or fail_ret(e)
    out = [e.if_only(e.not_(cve_has(e, cv)), fail(label + ": " + shown + " has no value"))]
    if spec == "type":
        return out + const_type_arg(e, label, cv, bind, fail)
    if spec == "expr":
        # a constant staged body: the constant form of `types.expr` (its `const_dynamic` aspect names that form)
        return out + [
            e.let(
                bind + "_ck",
                lookup(e, xx(e), cve_type(e, cv), asp_iface(e, "const_dynamic")),
            ),
            e.if_only(
                e.not_(
                    and_b(
                        e,
                        e.fld(e.v(bind + "_ck"), "is_some"),
                        is_equal(
                            e,
                            xx(e),
                            e.mb.types_expr(),
                            bim(
                                e,
                                asp_iface(e, "const_dynamic"),
                                "dynamic_form",
                                e.fld(e.v(bind + "_ck"), "value"),
                                xx(e),
                            ),
                        ),
                    )
                ),
                fail(
                    e.cat(
                        e.s(label + ": " + shown + " must be a staged body, not a "),
                        ty_desc(e, cve_type(e, cv)),
                    )
                ),
            ),
            e.let(bind, e.call(e.eval_builtin("expr_cell"), cve_value(e, cv))),
        ]
    if spec == "voc":
        return out + [
            e.if_only(
                e.match_er(
                    e.call(e.mb.reinterpret(), e.tup(loc(e), cve_value(e, cv), voc_t(e))),
                    "__o",
                    e.mb.as_(e.b(False), bool_t(e)),
                    e.mb.as_(e.b(True), bool_t(e)),
                ),
                fail(label + ": " + shown + " must be a constant object"),
            ),
            e.let(bind, cve_value(e, cv)),
        ]
    if spec == "code":
        return out + [e.let(bind, cv)]
    if spec == "key":
        return out + [
            e.let(
                bind + "_ko",
                e.call(e.eval_builtin("constkey_extract"), e.rec(p("xx", xx(e)), p("value", cve_value(e, cv)))),
            ),
            e.if_only(
                e.not_(e.fld(e.v(bind + "_ko"), "is_some")),
                fail(
                    e.cat(
                        e.s(label + ": " + shown + " must be a constant key, not a "),
                        ty_desc(e, cve_type(e, cv)),
                    )
                ),
            ),
            e.let(bind, e.fld(e.v(bind + "_ko"), "value")),
        ]
    if spec == "wrapper":
        return out + [
            e.if_only(
                e.not_(is_wrapper(e, xx(e), cve_value(e, cv))),
                fail(label + ": " + shown + " must be a declaration, dependency or constructor (a lowering wrapper)"),
            ),
            e.let(bind, cve_value(e, cv)),
        ]
    if spec == "int":
        return out + const_int(e, cv, bind, fail(label + ": " + shown + " must be a constant integer"))
    if spec == "bool":
        return out + [
            e.let(
                bind + "_bk",
                lookup(e, xx(e), cve_type(e, cv), e.mb.eval_aspect_bool_const()),
            ),
            e.if_only(
                e.not_(e.fld(e.v(bind + "_bk"), "is_some")),
                fail(label + ": " + shown + " must be a constant bool"),
            ),
            e.let(
                bind,
                bim(
                    e,
                    e.mb.eval_aspect_bool_const(),
                    "get",
                    e.fld(e.v(bind + "_bk"), "value"),
                    cve_value(e, cv),
                ),
            ),
        ]
    if spec == "str":
        return out + [
            e.let(
                bind + "_sk",
                lookup(e, xx(e), cve_type(e, cv), e.mb.eval_aspect_string_const()),
            ),
            e.if_only(
                e.not_(e.fld(e.v(bind + "_sk"), "is_some")),
                fail(label + ": " + shown + " must be a constant string"),
            ),
            e.let(
                bind,
                bim(
                    e,
                    e.mb.eval_aspect_string_const(),
                    "get",
                    e.fld(e.v(bind + "_sk"), "value"),
                    cve_value(e, cv),
                ),
            ),
        ]
    if spec[0] == "obj":
        # a constant host object (`voc`), its data of the host type: each reinterpretation that fails is the error
        host_t = spec[1]
        return out + [
            e.let(
                bind + "_o",
                reinterpret_opt(e, cve_value(e, cv), voc_t(e), bind + "_oo"),
            ),
            e.if_only(
                e.not_(e.fld(e.v(bind + "_o"), "is_some")),
                fail(label + ": " + shown + " must be a constant object"),
            ),
            e.let(
                bind + "_d",
                reinterpret_opt(
                    e,
                    e.fld(e.fld(e.v(bind + "_o"), "value"), "data"),
                    host_t,
                    bind + "_od",
                ),
            ),
            e.if_only(
                e.not_(e.fld(e.v(bind + "_d"), "is_some")),
                fail(label + ": " + shown + " is a constant object of another kind"),
            ),
            e.let(bind, e.fld(e.v(bind + "_d"), "value")),
        ]
    if spec[0] == "tuple":
        _, elem_spec, elem_t = spec
        return out + [
            *tuple_elements_any(
                e,
                label + ": " + shown + " must be a constant tuple",
                cv,
                bind + "_es",
                fail,
            ),
            e.let(bind, e.list_new(elem_t)),
            *parts_each(
                e,
                fail,
                bind,
                lambda part: e.foreach(
                    e.v(bind + "_es"),
                    bind + "_el",
                    part.block(
                        *const_arg(e, label, e.v(bind + "_el"), elem_spec, bind + "_x", fail=part.fail),
                        e.push(e.v(bind), e.v(bind + "_x")),
                    ),
                ),
            ),
        ]
    if spec[0] == "rec":
        fields = spec[1]
        rk = asp_iface(e, "record")
        out += [
            e.let(bind + "_rk", lookup(e, xx(e), cve_type(e, cv), rk)),
            e.if_only(
                e.not_(e.fld(e.v(bind + "_rk"), "is_some")),
                fail(label + ": " + shown + " must be a record"),
            ),
            e.let(
                bind + "_fs",
                bim(
                    e,
                    rk,
                    "take_fields",
                    e.fld(e.v(bind + "_rk"), "value"),
                    e.rec(p("xx", xx(e)), p("loc", loc(e)), p("value", cve_value(e, cv))),
                ),
            ),
        ]
        if not fail.aggregates:
            for f, fspec in fields:
                out += const_arg(
                    e,
                    label,
                    unwrap_or(e, e.call_m(e.v(bind + "_fs"), "get", e.s(f)), fail),
                    fspec,
                    bind + "_" + f,
                    f,
                    fail,
                )
            return out + [e.let(bind, e.rec(*[p(f, e.v(bind + "_" + f)) for f, _ in fields]))]
        # every field is taken (an option, none when it failed) before any failure leaves
        c = bind + "_ec"
        out.append(gather_let(e, c))
        for f, fspec in fields:
            out.append(
                part_opt(
                    e,
                    c,
                    bind + "_" + f,
                    bound_type(e, fspec),
                    lambda field_fail, f=f, fspec=fspec: const_arg(
                        e,
                        label,
                        unwrap_or(e, e.call_m(e.v(bind + "_fs"), "get", e.s(f)), field_fail),
                        fspec,
                        bind + "_" + f,
                        f,
                        field_fail,
                    ),
                )
            )
        out.append(fail_gathered(e, c, fail))
        return out + [
            *[part_value(e, bind + "_" + f) for f, _ in fields],
            e.let(bind, e.rec(*[p(f, e.v(bind + "_" + f)) for f, _ in fields])),
        ]
    if spec[0] in ("map", "keyed"):
        # a map from names to values of the spec: a record's fields by name, or a constant map (a constant object
        # holding the host map, as a lowered host map is); "keyed" keys a part by its key (any constkey), "map" by
        # its key's string (a name outside: a host member)
        vspec = spec[1]
        keyed_ = spec[0] == "keyed"
        vt = spec_type(e, vspec)
        rk = asp_iface(e, "record")
        return out + [
            e.let(bind + "_rk", lookup(e, xx(e), cve_type(e, cv), rk)),
            e.let(bind, e.map_new(e.mb.types_constkey() if keyed_ else str_(e), vt)),
            e.if_else(
                e.fld(e.v(bind + "_rk"), "is_some"),
                e.seq(
                    e.let(
                        bind + "_fs",
                        bim(
                            e,
                            rk,
                            "take_fields",
                            e.fld(e.v(bind + "_rk"), "value"),
                            e.rec(
                                p("xx", xx(e)),
                                p("loc", loc(e)),
                                p("value", cve_value(e, cv)),
                            ),
                        ),
                    ),
                    *parts_each(
                        e,
                        fail,
                        bind,
                        lambda part: e.foreach(
                            e.v(bind + "_fs"),
                            bind + "_en",
                            part.block(
                                *const_arg(
                                    e,
                                    label,
                                    unwrap_or(e, e.fld(e.v(bind + "_en"), "value"), part.fail),
                                    vspec,
                                    bind + "_x",
                                    shown,
                                    part.fail,
                                ),
                                e.call_m(
                                    e.v(bind),
                                    "put",
                                    e.tup(
                                        (
                                            e.fld(e.v(bind + "_en"), "key")
                                            if keyed_
                                            else key_name(
                                                e,
                                                e.fld(e.v(bind + "_en"), "key"),
                                                part.fail,
                                                label + ": the keys of " + shown + " must be strings",
                                            )
                                        ),
                                        (wrapper_data(e, e.v(bind + "_x")) if vspec == "wrapper" else e.v(bind + "_x")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                e.seq(
                    e.let(
                        bind + "_o",
                        reinterpret_opt(e, cve_value(e, cv), voc_t(e), bind + "_oo"),
                    ),
                    e.if_only(
                        e.not_(e.fld(e.v(bind + "_o"), "is_some")),
                        fail(label + ": " + shown + " must be a record or a map"),
                    ),
                    e.let(
                        bind + "_d",
                        reinterpret_opt(
                            e,
                            e.fld(e.fld(e.v(bind + "_o"), "value"), "data"),
                            e.map_type(e.mb.types_constkey() if keyed_ else str_(e), vt),
                            bind + "_od",
                        ),
                    ),
                    e.if_only(
                        e.not_(e.fld(e.v(bind + "_d"), "is_some")),
                        fail(label + ": " + shown + " is a map of another kind"),
                    ),
                    e.foreach(
                        e.fld(e.v(bind + "_d"), "value"),
                        bind + "_en",
                        e.call_m(
                            e.v(bind),
                            "put",
                            e.tup(
                                e.fld(e.v(bind + "_en"), "key"),
                                e.fld(e.v(bind + "_en"), "value"),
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


def const_factory(e, out, bind, name, host_fn, spec, result=None, check=None):
    """A const function `name` (bound as `bind`) over the host function `host_fn` (an expression at the module
    level): its argument, a constant of the shape `spec` (`const_arg`), is the host function's, and the host
    function's result (a type, a declaration's lowering wrapper: data) is yielded as a constant, lowered into the
    caller's stage (so a wrapper is the function value inside a target body, and stays the wrapper in host code).
    `result` (the spec of that result) makes it serve runtime arguments too (`const_fn`); `check(arg)` makes the
    statements validating the host argument `arg` first, leaving with `fail_ret` on a bad one.
    """
    const_fn(
        e,
        out,
        bind,
        name,
        body(
            e,
            *const_arg(e, name, a(e, "argument"), spec, "__a"),
            *(() if check is None else check(e.v("__a"))),
            e.let("__r", e.call(e.lower(host_fn), e.v("__a"))),
            e.ret(
                ok_cve(
                    e,
                    unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), e.stage(e.lower(e.v("__r"))))),
                )
            ),
        ),
        result=result,
        arg=spec,
    )


def record_impl_const_fn(e, out, target):
    """The const function `<target>.record_impl({rec, fields})` over the host function `c_record_impl`: gives a
    declared record its fields; its result is `()`. Runtime arguments (a declaration and field types host code made
    at its runtime) are served too, as the other factories' are."""
    spec = ("rec", [("rec", "type"), ("fields", ("keyed", "type"))])
    const_fn(
        e,
        out,
        "record_impl_b",
        target + ".record_impl",
        body(
            e,
            *const_arg(e, target + ".record_impl", a(e, "argument"), spec, "__a"),
            e.call(e.lower(e.v("c_record_impl")), e.v("__a")),
            const_result(e),
        ),
        result=("rec", []),
        arg=spec,
    )


def macro_call(e, fn_mod, arg):
    """Host expression: the constant result (a code value) of the const function `fn_mod` (a module-level expression
    of the host's module) called on `arg` (a staged expression over lowered host constants), evaluated in the host's
    context (the const function's caller); errors leave the method."""
    return unwrap_cve_m(e, macro_result(e, fn_mod, arg))


def macro_type(e, label, fn_mod, arg, bind):
    """Host statements binding `bind` to the type the const function `fn_mod` (see `macro_call`) yields."""
    return [
        e.let(bind + "_cv", macro_call(e, fn_mod, arg)),
        *const_type_arg(e, label, e.v(bind + "_cv"), bind),
    ]


def macro_result(e, fn_mod, arg):
    """Host expression: the eresult of the constant result of the const function `fn_mod` called on `arg` (see
    `macro_call`, which leaves the method on its errors)."""
    return const_eval_in(e, xx(e), loc(e), e.stage(e.call(up(e, fn_mod, 2), arg)))


def macro_types(e, label, fn_mod, arg, bind, fields, values=()):
    """Host statements binding `bind_<field>` to each type field `fields` and each value field `values` of the record
    the const function `fn_mod` (see `macro_call`) yields."""
    return [e.let(bind + "_cv", macro_call(e, fn_mod, arg)), *macro_fields(e, label, bind, fields, values)]


def macro_fields(e, label, bind, fields, values=(), fail=None):
    """`macro_types` over the macro's result already bound to `bind + "_cv"`, its errors leaving by `fail` (the error
    result by default): binds `bind_<field>` to each type field `fields` (every one taken before their errors leave)
    and each value field `values`."""
    fail = fail or fail_ret(e)
    c = bind + "_ec"
    out = [*record_fields(e, label, e.v(bind + "_cv"), bind + "_f", fail), gather_let(e, c)]
    for f in fields:
        out.append(
            part_opt(
                e,
                c,
                bind + "_" + f,
                ty(e),
                lambda ffail, f=f: const_type_arg(
                    e, label, unwrap_or(e, e.call_m(e.v(bind + "_f"), "get", e.s(f)), ffail), bind + "_" + f, ffail
                ),
            )
        )
    out.append(fail_gathered(e, c, fail))
    out += [part_value(e, bind + "_" + f) for f in fields]
    for f in values:
        out.append(e.let(bind + "_" + f, cve_value(e, unwrap_or(e, e.call_m(e.v(bind + "_f"), "get", e.s(f)), fail))))
    return out


def macros_deferred(e, label, *calls):
    """Host statements of a const function's body running every macro of `calls` (`(fn_mod, arg, bind, fields,
    values)`, as `macro_types` takes them; `fields` None: the macro yields a type, bound to `bind` as `macro_type`
    does) before any of their errors leaves: all of them are the method's error result together. The module binds
    `errs`."""
    out = deferred_m(
        e, cve_t(e), *[(bind + "_cv", macro_result(e, fn_mod, arg)) for fn_mod, arg, bind, _, _ in calls], c="__mc"
    )
    for _, _, bind, fields, value_fields in calls:
        if fields is None:
            out += const_type_arg(e, label, e.v(bind + "_cv"), bind)
        else:
            out += macro_fields(e, label, bind, fields, value_fields)
    return out


def record_fields(e, label, cv, bind, fail=None):
    """Binds `bind` to the fields (a map of name to code-value) of the record `cv`, else leaves by `fail(message)`
    (the error result by default)."""
    fail = fail or fail_ret(e)
    return [
        e.let(bind + "_rk", lookup(e, xx(e), cve_type(e, cv), asp_iface(e, "record"))),
        e.if_only(
            e.not_(e.fld(e.v(bind + "_rk"), "is_some")),
            fail(label + ": " + bind + " must be a record"),
        ),
        e.let(
            bind,
            bim(
                e,
                asp_iface(e, "record"),
                "take_fields",
                e.fld(e.v(bind + "_rk"), "value"),
                e.rec(p("xx", xx(e)), p("loc", loc(e)), p("value", cve_value(e, cv))),
            ),
        ),
    ]


def field(e, fields, name):
    """The field `name` (a Python string, or a string expression) of the record fields `fields`."""
    return unwrap_cve_m(e, e.call_m(fields, "get", e.s(name) if isinstance(name, str) else name))


def const_result(e, *fields):
    """The const function's return of the record of the host values `fields` (name, host expression pairs; a list of
    pairs is a nested record) as a constant: each value lowered into a constant stage.
    """

    def rec(fields_):
        return e.rec(*[p(name, rec(value) if isinstance(value, list) else e.lower(value)) for name, value in fields_])

    return e.ret(ok_cve(e, unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), e.stage(rec(fields))))))


def bound_type(e, spec):
    """The host type of the local `const_arg` binds for `spec`: `spec_type`, but a wrapper is bound as the value it
    is (a map of wrappers holds their data, `wrapper_data`)."""
    if spec == "wrapper":
        return e.mb.eval_value()
    if not isinstance(spec, str) and spec[0] == "rec":
        return e.rec(*[p(f, bound_type(e, fspec)) for f, fspec in spec[1]])
    return spec_type(e, spec)


def spec_type(e, spec):
    """The host type of a value `const_arg` binds for `spec`."""
    if spec == "type":
        return ty(e)
    if spec == "str":
        return str_(e)
    if spec == "int":
        return int_t(e)
    if spec == "bool":
        return bool_t(e)
    if spec == "expr":
        return e.mb.types_expr()
    if spec == "voc":
        return e.mb.eval_value()
    if spec == "wrapper":
        return e.mb.types_lower_empty()
    if spec == "code":
        return cve_t(e)
    if spec == "key":
        return e.mb.types_constkey()
    if spec[0] == "obj":
        return spec[1]
    if spec[0] == "tuple":
        return e.list_type(spec[2])
    if spec[0] == "rec":
        return e.rec(*[p(f, spec_type(e, fspec)) for f, fspec in spec[1]])
    if spec[0] == "map":
        return e.map_type(str_(e), spec_type(e, spec[1]))
    if spec[0] == "keyed":
        return e.map_type(e.mb.types_constkey(), spec_type(e, spec[1]))
    raise ValueError("spec_type: unknown spec " + repr(spec))


def const_fn(e, out, bind, name, body_, d="d", result=None, arg=None):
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
        fn_def(
            e,
            out,
            name,
            twin,
            e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("argument", cve_t(e))),
            e.call(e.mb.types_eresult(), cve_t(e)),
        )
        fn_impl(e, out, twin, body_)

        runtime = e.mb.labeled(
            "r",
            e.seq(
                # `arg` for `xx(e)`/`loc(e)` inside the stage: the host's runtime context (a compile-time context is
                # evaluation-local, never lifted), under the dynamic target, and the call's location lowered in.
                e.let("__vx", e.call(e.eval_builtin("eval_context"), e.tup())),
                e.let(
                    "arg",
                    e.rec(
                        p(
                            "xx",
                            e.call(
                                e.eval_builtin("expr_context"),
                                e.rec(
                                    p(
                                        "scope",
                                        e.call(
                                            e.eval_builtin("scope"),
                                            e.rec(
                                                p("vx", e.v("__vx")),
                                                p(
                                                    "entries",
                                                    e.map_new(
                                                        e.mb.types_constkey(),
                                                        e.mb.eval_binding(),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                    p(
                                        "target",
                                        e.call(e.eval_builtin("target_dynamic"), e.tup()),
                                    ),
                                    p("vx", e.v("__vx")),
                                    p("exception_type", e.mb.opt_none_type()),
                                ),
                            ),
                        ),
                        p("loc", e.lower(loc(e))),
                    ),
                ),
                e.let("__v", graft(e, a(e, "argument"))),
                # The runtime argument as a constant: lifted by a stage of its own.
                # Errors here are the host's own at its runtime (module-level code): they are thrown to its top level.
                e.let(
                    "__acv",
                    module_must(e, const_eval_in(e, xx(e), loc(e), e.stage(e.lower(e.v("__v"))))),
                ),
                e.let(
                    "__cv",
                    module_must(
                        e,
                        e.call(
                            up(e, e.v(twin), 2),
                            e.rec(
                                p("xx", xx(e)),
                                p("loc", loc(e)),
                                p("argument", e.v("__acv")),
                            ),
                        ),
                    ),
                ),
                *const_arg(e, name, e.v("__cv"), result, "__o", fail=fail_module(e)),
                e.mb.return_to("r", e.v("__o")),
            ),
        )
        not_const = Fail(
            lambda msg: e.mb.return_to("c", e.mb.as_(e.b(False), bool_t(e))),
            lambda errs: e.mb.return_to("c", e.mb.as_(e.b(False), bool_t(e))),
            False,
        )
        body_ = body(
            e,
            e.if_only(
                e.not_(cve_has(e, a(e, "argument"))),
                ret_m(e, err_cve(e, loc(e), name + ": argument has no value")),
            ),
            e.let(
                "__const",
                e.mb.labeled(
                    "c",
                    e.seq(
                        *const_arg(e, name, a(e, "argument"), arg, "__c", fail=not_const),
                        e.mb.return_to("c", e.mb.as_(e.b(True), bool_t(e))),
                    ),
                ),
            ),
            e.if_only(
                e.not_(e.v("__const")),
                ret_m(
                    e,
                    ok_cve(
                        e,
                        unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), e.stage(runtime))),
                    ),
                ),
            ),
            e.ret(
                e.call(
                    e.lower(e.v(twin)),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p("argument", a(e, "argument")),
                    ),
                )
            ),
        )
    out.append(e.let(bind, e.call_m(e.v(d), "const_func", e.s(name))))
    out.append(
        e.call_m(
            e.v(bind),
            "impl",
            e.rec(
                p("impl_body", e.stage(body_)),
                p("exception_type", e.mb.opt_none_type()),
                p("description", e.opt_none(str_(e))),
            ),
        )
    )


def code_seq(e, *codes):
    """The target's sequence of the host code values `codes`: an eresult(code)."""
    return bim(
        e,
        e.mb.eval_target(),
        "seq",
        e.fld(xx(e), "target"),
        e.rec(p("loc", loc(e)), p("entries", e.list_new(code_t(e), *codes))),
    )


def run_flush(e, runs, state):
    """Closes the open run `state` (a record `{key, run}` of a run-length encoding of lines' locations: `run` the
    signed count of lines so far, positive for lines at one location, negative for structural lines): its length
    onto `runs`."""
    return e.if_only(
        e.not_(e.eq(e.fld(state, "run"), e.int_of(0))),
        e.seq(push(e, runs, e.fld(state, "run")), e.mb.set(e.fld(state, "run"), e.int_of(0))),
    )


def run_line(e, lines, locs, runs, state, text, key, loc_opt):
    """The rendered line `text` onto `lines`, in the run keyed `key` (an instruction's location key, or -1 for a
    structural line) at the location `loc_opt` (an option, read when `key` is an instruction's): a new key closes
    the open run (`run_flush`) and, for a location run, stores the location once onto `locs`."""
    run = e.fld(state, "run")
    return e.seq(
        push(e, lines, text),
        e.if_only(
            e.not_(e.eq(e.fld(state, "key"), key)),
            e.seq(
                run_flush(e, runs, state),
                e.mb.set(e.fld(state, "key"), key),
                e.if_only(e.mb.operator_ge(key, e.int_of(0)), push(e, locs, e.fld(loc_opt, "value"))),
            ),
        ),
        e.if_else(
            e.mb.operator_ge(e.fld(state, "key"), e.int_of(0)),
            e.incr(run),
            e.mb.set(run, e.mb.operator_sub(run, e.int_of(1))),
        ),
    )


def call_result(e, result_expr):
    """Statements ending a function `call` body: return the code-value `result_expr`, with the callee's own code
    (`self`, which a field access may have given hoisted code) run first."""
    return [
        e.let("__r", result_expr),
        e.let(
            "__c",
            unwrap_m(
                e,
                code_seq(e, cve_code(e, a(e, "function")), cve_code(e, e.v("__r"))),
                e.mb.types_cve(),
            ),
        ),
        ret_m(
            e,
            ok_cve(
                e,
                e.if_else(
                    cve_has(e, e.v("__r")),
                    cv_of(e, e.v("__c"), cve_value(e, e.v("__r"))),
                    cv_no(e, e.v("__c")),
                ),
            ),
        ),
    ]


def target_drop_body(e):
    """Target `drop`: emit the value type's drop aspect when the value has one."""
    none = e.eresult_ok(code_t(e), code_none(e, loc(e)))
    return body(
        e,
        e.if_only(e.not_(cve_has(e, a(e, "cv"))), ret_m(e, none)),
        e.let(
            "asp",
            lookup(e, xx(e), cve_type(e, a(e, "cv")), drop_i(e)),
        ),
        e.if_only(
            e.fld(e.v("asp"), "is_some"),
            ret_m(
                e,
                bim(
                    e,
                    drop_i(e),
                    "drop",
                    e.fld(e.v("asp"), "value"),
                    e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", a(e, "cv"))),
                ),
            ),
        ),
        e.ret(none),
    )


def use_then(e, res, on_ok, result_type):
    """The eresult of `result_type`: `on_ok(u)` over the value `u` of the binding use `res` (an eresult(cve)), or
    `res`'s errors."""
    return e.match_er(res, "__u", on_ok(e.v("__u")), e.eresult_errs(result_type, e.v("__u")))


def binding_drop_body(e):
    """Binding `drop`: consume the binding's value and drop it through the target."""
    used = bim(
        e,
        e.mb.eval_binding(),
        "use",
        outer(e),
        e.rec(
            p("xx", xx(e)),
            p("loc", loc(e)),
            p("setter", e.call(e.mb.eval_binding_setter_consumed(), e.tup())),
            p("code", code_none(e, loc(e))),
        ),
    )
    return use_then(
        e,
        used,
        lambda u: e.call(e.mb.eval_drop_value(), e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", u))),
        e.mb.types_code(),
    )


def type_can_cast_from(e, xx_, loc_, self_, src):
    return bim(
        e,
        e.mb.eval_type(),
        "can_cast_from",
        self_,
        e.rec(p("xx", xx_), p("loc", loc_), p("source_type", src)),
    )


def type_can_convert(e, xx_, loc_, src, dest):
    """Whether a value of `src` converts to `dest` the way `cast_value` converts it: `src` casts to `dest`, or
    `dest` casts from `src`."""
    return or_b(
        e,
        bim(
            e,
            e.mb.eval_type(),
            "can_cast_to",
            src,
            e.rec(p("xx", xx_), p("loc", loc_), p("dest_type", dest)),
        ),
        type_can_cast_from(e, xx_, loc_, dest, src),
    )


def to_str(e, v):
    return e.to_str(v)


def num(e, v):
    return e.n(v)


def op_id(e, op_):
    return e.eval_builtin("aspect_operator_" + op_ + "_id")


def op_iface(e, op_):
    return e.eval_builtin("operator_" + op_)


def asp_id(e, name):
    return e.eval_builtin("aspect_" + name + "_id")


def asp_iface(e, name):
    return e.eval_builtin("aspect_" + name)


def def_iface(e, out, name, *methods, d="d", id_name=None):
    """An interface `name` (its aspect id bound as `id_name`, `<name>_id` by default) with `methods`: `(key, ret)`
    for a method of no argument, `(key, arg, ret)` with one."""
    out.append(e.let(name, e.call_m0(e.v(d), "interface")))
    out.append(e.interface_impl(e.v(name), True))
    out.append(e.let(id_name or name + "_id", e.call_m0(e.v(name), "aspect_id")))
    for m in methods:
        key, arg, value = m if len(m) == 3 else (m[0], e.tup(), m[1])
        out.append(
            e.call_m(
                e.v(name),
                "func",
                e.rec(
                    p("name", e.s(key)),
                    p("arg", arg),
                    p("ret", e.option_type_some(value)),
                ),
            )
        )


def def_obj(e, out, name, desc, inner_type, d="d"):
    out.append(e.let(name, e.def_object(e.v(d), desc)))
    out.append(e.object_impl(e.v(name), inner_type))


def method(e, out, obj, name, arg_type, ret, body_):
    out.append(e.method_impl(e.v(obj), name, arg_type, e.option_type_some(ret), e.stage(body_)))


def ret_m(e, value):
    return e.mb.return_to("m", value)


def body(e, *exprs):
    seq = e.seq(*exprs)
    if not returns_to(seq, "m"):
        return seq
    return e.mb.labeled("m", seq)


def _body_stmts(e, body_):
    """The statements of `body_` (a `body(...)`) for splicing into an enclosing body: a plain sequence is spliced as
    it is (a `return` exits the innermost sequence, so a nested one would keep the returns to itself and yield
    nothing to the enclosing body); a labeled one, or any other value expression, is returned.
    """
    ((kind, v),) = body_["variant"].items()
    if kind == "seq":
        return list(v)
    return [e.ret(body_)]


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
        return any(returns_to(x, label) for x in v)
    if kind == "set":
        return returns_to(v["base"], label) or returns_to(v["value"], label)
    if kind == "try":
        if returns_to(v["body"], label) or _returns_to_opt(v["finally_block"], label):
            return True
        if "none" in v["catch_clause"]:
            return False
        c = v["catch_clause"]["some"]
        return (
            returns_to(c["binding_name"], label)
            or returns_to(c["exception_type"], label)
            or returns_to(c["body"], label)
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


def unwrap_m(e, res, ret_inner):
    return e.match_er(res, "__r", e.v("__r"), ret_m(e, e.eresult_errs(ret_inner, e.v("__r"))))


def unwrap_cve_m(e, res):
    return unwrap_m(e, res, e.mb.types_cve())


def unwrap_or(e, res, fail):
    """The `ok` of the eresult(cve) `res`; its errors leave by `fail.errs(errors)` (`fail_ret`: the error result)."""
    return e.match_er(res, "__r", e.v("__r"), fail.errs(e.v("__r")))


def and_b(e, a_, b_):
    return e.if_else(a_, b_, e.b(False))


def or_b(e, a_, b_):
    return e.if_else(e.not_(a_), b_, e.b(True))


def is_target_code(e, code_tp):
    return e.eq(
        e.match_of(code_tp, "__c", None, p("none", e.int_of(0)), p("target", e.int_of(1))),
        e.int_of(1),
    )


def variant_is(e, value, *names):
    """Host expression: whether the union value `value` is one of the variants `names`."""
    return e.match_of(
        value,
        "__k",
        e.mb.as_(e.b(False), e.mb.types_bool()),
        *[p(n, e.mb.as_(e.b(True), e.mb.types_bool())) for n in names],
    )


def set_func(e, out, qual, name, arg_type, ret, body_, exc=None, declare=True, fails=False):
    """A function of the definition set `d` declared (as `name_b`, named `qual.name`) and implemented in one step,
    its value bound as `name`; `ret` is None for one yielding nothing, `exc` its exception type (None: it does not
    throw). `declare` false: `name_b` and `name` are bound already (declared ahead of their bodies). `fails`: it
    returns `eresult(ret)`, its body written in the failing style (`fn_fails`)."""
    if fails:
        e.fail_types[name] = (ret, None)
        body_ = e.mb._node(fails_mod.FAILING_FN, {"body": body_, "result_type": e.lower(ret), "value_type": None})
        ret = e.call(e.mb.types_eresult(), ret)
    ret_type = e.option_type_some(ret) if ret is not None else e.option_type_none()
    exc_type = e.mb.opt_some_type(exc) if exc is not None else e.option_type_none()
    if declare:
        out.append(e.let(name + "_b", e.def_func(e.v("d"), qual + "." + name)))
    out.append(e.func_impl(e.v(name + "_b"), arg_type, ret_type, exc_type, e.stage(body_)))
    if declare:
        out.append(e.let(name, e.fld(e.v(name + "_b"), "func")))


def fn_def(e, out, target, name, arg_type, ret):
    out.append(e.let(name + "_b", e.def_func(e.v("d"), target + "." + name)))
    out.append(e.let(name, e.fld(e.v(name + "_b"), "func")))
    e.fn_sigs[name] = [arg_type, e.option_type_some(ret), e.option_type_none()]
    e.fn_ret_types[name] = ret
    return e.v(name)


def fn_impl(e, out, name, body_expr):
    sig = e.fn_sigs.pop(name)
    if name in e.fail_types:
        result_type, boxed = e.fail_types[name]
        body_expr = e.mb._node(
            fails.FAILING_FN,
            {
                # The body is one stage below the signature: the types are lowered into it.
                "body": body_expr,
                "result_type": e.lower(result_type if boxed is None else boxed),
                "value_type": None if boxed is None else e.lower(result_type),
            },
        )
    out.append(e.func_impl(e.v(name + "_b"), sig[0], sig[1], sig[2], e.stage(body_expr)))


def fails_imported(e, name, result_type, boxed=None):
    """Registers `name`, a failing host function of an imported module bound under that name, as failing here (its
    calls are unwrapped as the module's own are); `result_type` and `boxed` as its `fn_fails`."""
    e.fail_types[name] = (result_type, boxed)


def fn_fails(e, name, boxed=None):
    """The host function `name` can fail: it returns `eresult(T)` of its declared result `T`, its body written as if
    failures (`fail_err`, `must_ok`, calls to the module's other failing host functions) left it directly and its
    returns were values (resolved by `fails`). A primitive `T` is carried as its box type `boxed` (an eresult holds
    objects): returned as it, read back as `T`."""
    result_type = e.fn_ret_types[name]
    e.fail_types[name] = (result_type, boxed)
    e.fn_sigs[name][1] = e.option_type_some(e.call(e.mb.types_eresult(), result_type if boxed is None else boxed))


def accessor(e, x, obj, field, typ):
    method(e, x, obj, field, e.tup(), typ, in_(e, field))


def p_(e, key):
    return e.fld(e.v("p"), key)


def artifact_exporter_impl(e, obj):
    xx_ = e.v("arg")
    dyn_const = e.fld(lookup(e, xx_, lt(e, obj), asp_iface(e, "dynamic_const")), "value")
    const_form = bim(e, asp_iface(e, "dynamic_const"), "const_form", dyn_const, xx_)
    aspect = e.fld(lookup(e, xx_, const_form, asp_iface(e, "artifact")), "value")
    return e.opt_some(
        e.eval_builtin("artifact_exporter"),
        bim0(e, asp_iface(e, "artifact"), "exporter", aspect),
    )


def view_result(e, cv, typ):
    """Ends a constructor call (`callable_type`'s statements): the code value `cv` viewed as the type `typ` (a view
    over its representation, values.atz's `retag`), returned after the callee's own code.
    """
    return e.seq(
        e.let("__pr", cv),
        e.let("__o", retag_values(e, e.v("__pr"), typ)),
        ret_m(
            e,
            ok_cve(
                e,
                cv_of(
                    e,
                    unwrap_m(
                        e,
                        code_seq(e, cve_code(e, a(e, "function")), cve_code(e, e.v("__o"))),
                        e.mb.types_cve(),
                    ),
                    cve_value(e, e.v("__o")),
                ),
            ),
        ),
    )


def callable_type(e, x, obj, desc, fields, same, binding, stmts, exception_type=None):
    """A library's callable object type `obj` (a constructor, a converter) over `fields` (its own interface
    `<obj>_m`, every field exposed): described by `desc` (a host string expression), its own type, equal to another
    object of the interface when `same(other)` holds (`None`: any object of the interface), converting to and from
    nothing, bound by the empty binding `binding`; its call runs the host statements `stmts` (over `function` and
    `argument`) and throws `exception_type` (an expression over the object's fields; none by default).
    """
    iface = obj + "_m"
    def_iface(e, x, iface, *fields)
    def_obj(e, x, obj, "callable", e.rec(*fields))
    x.append(e.impl_interface(e.v(obj), t(e, iface), *[p(f, in_(e, f)) for f, _ in fields]))
    is_iface = has(e, xx(e), a(e, "other"), iface)
    self_type(
        e,
        x,
        obj,
        desc,
        e.aspect_dispatch(asp_id(e, "function"), asp_id(e, "bind")),
        no_cast_from(e),
        cast_from_panic(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(e, e.ret(is_iface if same is None else and_b(e, is_iface, same(a(e, "other"))))),
    )
    x.append(e.impl_interface(e.v(obj), e.mb.eval_aspect_bind(), p("bind", bind_empty(e, binding))))
    x.append(
        e.impl_interface(
            e.v(obj),
            e.eval_builtin("aspect_function"),
            p("call", body(e, *stmts)),
            p("exception_type", e.option_type_lowered_none() if exception_type is None else exception_type),
        )
    )


def call_object(e, x, obj, desc, call_body):
    """A method value type `obj` (a `def_obj`, described `desc`): a value calling it runs `call_body` (its function
    aspect's `call`; `in_` reads the object's fields, `a(e, "argument")` the call's argument), as a reference's
    `move()` is."""
    no = e.mb.as_(e.b(False), bool_t(e))
    self_type(
        e,
        x,
        obj,
        e.s(desc),
        e.aspect_dispatch(asp_id(e, "function")),
        no,
        cast_to_panic(e),
        no,
        cast_to_panic(e),
        no,
    )
    x.append(
        e.impl_interface(
            e.v(obj),
            asp_iface(e, "function"),
            p("call", call_body),
            p("exception_type", e.option_type_lowered_none()),
        )
    )


def self_type(
    e,
    x,
    obj,
    desc,
    dispatch,
    can_cast_from,
    cast_from,
    can_cast_to,
    cast_to,
    is_equal_,
    exporter=None,
):
    """A type object `obj` that is its own type; `exporter` (an `option(eval.artifact_exporter)` expression) replaces
    the exporter of its data (`artifact_exporter_impl`) when the type exports itself.

    The type has its own identity (values.atz's `ident_i`, the aspect id minted here as `<obj>_ident_id`), answered
    ahead of `dispatch` so a type that delegates its other aspects to a representation never passes the
    representation's identity on: `is_equal` holds only for another type of this identity that `is_equal_` accepts.
    The module binds `values` (values.atz) before its types.

    Constants never lift: a type lifts only a runtime form of its own (a hand-written lift routed by its
    `dispatch`)."""
    def_iface(e, x, obj + "_ident")
    ident_t = e.lower(e.fld(e.v("values"), "ident_i"))
    x.append(e.impl_interface(e.v(obj), asp_iface(e, "type"), p("type", body(e, e.ret(outer(e))))))
    x.append(
        e.impl_interface(
            e.v(obj),
            e.fld(e.v("values"), "ident_i"),
            p("ident", body(e, e.ret(lv(e, obj + "_ident_id")))),
        )
    )
    same_ident = and_b(
        e,
        has_b(e, xx(e), a(e, "other"), ident_t),
        e.eq(
            bim0(e, ident_t, "ident", lookup_v(e, xx(e), a(e, "other"), ident_t)),
            lv(e, obj + "_ident_id"),
        ),
    )
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_type(),
            p(
                "artifact_exporter",
                artifact_exporter_impl(e, obj) if exporter is None else exporter,
            ),
            p("desc", desc),
            p(
                "aspect",
                e.mb.if_of(
                    [
                        (
                            e.eq(a(e, "key"), e.lower(e.fld(e.v("values"), "ident_id"))),
                            e.opt_some(e.mb.types_aspect(), outer(e)),
                        )
                    ],
                    dispatch,
                ),
            ),
            p("can_cast_from", can_cast_from),
            p("cast_from", cast_from),
            p("can_cast_to", can_cast_to),
            p("cast_to", cast_to),
            p(
                "is_equal",
                body(
                    e,
                    e.if_only(e.not_(same_ident), ret_m(e, dfalse(e))),
                    *_body_stmts(e, is_equal_),
                ),
            ),
        )
    )


def no_cast_to(e):
    return e.mb.as_(e.b(False), bool_t(e))


def cast_to_panic(e):
    return e.mb.panic(e.s("cast_to unreachable"))


def src_type(e):
    return a(e, "source_type")


def src_bits(e, marker):
    return acc(e, xx(e), src_type(e), marker, "bits")


def cv_bits(e, st, marker):
    return acc(e, xx(e), st, marker, "bits")


def op(e, x, obj, op_, body_expr):
    x.append(e.impl_interface(e.v(obj), op_iface(e, op_), p(op_, body(e, e.ret(body_expr)))))


def num_op(e, x, obj, op_, ifaces, body_expr):
    """`op` for a binary operator (not a shift) of a register target's numeric type, `ifaces` its (integer, float,
    target type) aspect names. With a constant or an operand of the same type the operation is `body_expr`. Over
    an operand of another numeric type (the target's own integer or float type, not the 1-bit bool, not a wrapper
    reading as one) it widens losslessly: two integers of the same signedness to the wider one, two floats to the
    wider one, an integer to a float holding every value of it (its width at most half the float's, or at most 64
    for an 80-bit float, whose significand is 64 bits); the operator
    of the wider type then runs it. Signed with unsigned, and a pair neither side of which holds the other, is a
    captured error."""
    int_i, float_i, type_i = ifaces
    o = e.v("__o")

    def bits(t_, iface):
        return acc(e, xx(e), t_, iface, "bits")

    def numeric(t_):
        return and_b(
            e,
            or_b(
                e,
                and_b(
                    e,
                    has(e, xx(e), t_, int_i),
                    e.not_(e.eq(bits(t_, int_i), num(e, 1))),
                ),
                has(e, xx(e), t_, float_i),
            ),
            is_equal(e, xx(e), t_, acc(e, xx(e), t_, type_i, "ssa")),
        )

    def holds(t_, o_):
        return e.if_else(
            has(e, xx(e), t_, int_i),
            and_b(
                e,
                has(e, xx(e), o_, int_i),
                e.mb.operator_le(bits(o_, int_i), bits(t_, int_i)),
            ),
            e.if_else(
                has(e, xx(e), o_, float_i),
                e.mb.operator_le(bits(o_, float_i), bits(t_, float_i)),
                or_b(
                    e,
                    e.mb.operator_le(e.mb.operator_mul(bits(o_, int_i), num(e, 2)), bits(t_, float_i)),
                    and_b(
                        e,
                        e.eq(bits(t_, float_i), num(e, 80)),
                        e.mb.operator_le(bits(o_, int_i), num(e, 64)),
                    ),
                ),
            ),
        )

    def fail(msg):
        return ret_m(
            e,
            err_cve(
                e,
                loc(e),
                e.cat(
                    e.s(op_ + ": "),
                    ty_desc(e, outer(e)),
                    e.s(" and "),
                    ty_desc(e, o),
                    e.s(msg),
                ),
            ),
        )

    stmts = [
        e.let("__bt", cve_type(e, a(e, "base"))),
        e.let(
            "__o",
            e.if_else(
                is_equal(e, xx(e), outer(e), e.v("__bt")),
                cve_type(e, a(e, "reference")),
                e.v("__bt"),
            ),
        ),
        e.if_only(
            and_b(
                e,
                numeric(outer(e)),
                and_b(e, numeric(o), e.not_(is_equal(e, xx(e), outer(e), o))),
            ),
            e.seq(
                e.if_only(
                    and_b(
                        e,
                        has(e, xx(e), outer(e), int_i),
                        and_b(
                            e,
                            has(e, xx(e), o, int_i),
                            e.not_(
                                e.eq(
                                    acc(e, xx(e), outer(e), int_i, "signed"),
                                    acc(e, xx(e), o, int_i, "signed"),
                                )
                            ),
                        ),
                    ),
                    fail(" mix signed and unsigned; convert one with wrap"),
                ),
                e.if_only(
                    e.not_(holds(outer(e), o)),
                    e.seq(
                        e.if_only(
                            e.not_(holds(o, outer(e))),
                            fail(" have no lossless common type; convert one with wrap, to_float or trunc"),
                        ),
                        e.if_only(
                            e.not_(has_b(e, xx(e), o, op_iface(e, op_))),
                            fail(": no " + op_ + " on the wider type"),
                        ),
                        ret_m(
                            e,
                            bim(
                                e,
                                op_iface(e, op_),
                                op_,
                                lookup_v(e, xx(e), o, op_iface(e, op_)),
                                e.rec(
                                    e.p("xx", xx(e)),
                                    e.p("loc", loc(e)),
                                    e.p("base", a(e, "base")),
                                    e.p("reference", a(e, "reference")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        ret_m(e, body_expr),
    ]
    x.append(e.impl_interface(e.v(obj), op_iface(e, op_), p(op_, body(e, *stmts))))


def marker_type(e, x, obj, desc, marker, dispatch):
    self_type(
        e,
        x,
        obj,
        e.s(desc),
        dispatch,
        can_cast_from_self(e),
        cast_from_self(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(e, e.ret(has(e, xx(e), a(e, "other"), marker))),
    )


def voc_t(e):
    return e.mb.builtin("types", "value_object_const")


def as_object(e, value):
    """`value` as a plain host object (a const value's data)."""
    return e.call(e.mb.must_reinterpret(), e.tup(value, e.mb.builtin("types", "object")))


def recv_of(e):
    """In a bound method's `call`: the receiver, the `recv` field (a code value) of the method value's type."""
    return in_(e, "recv")


def lookup_v(e, xx_, typ, iface_type):
    return e.fld(lookup(e, xx_, typ, iface_type), "value")


def unit_t(e):
    """The language's unit type, `()`."""
    return e.call(e.mb.builtin("types", "tuple"), e.list_new(e.mb.eval_type()))


def lower_wrap(e, type_expr):
    """The lowering wrapper (`eval.lower_empty`) over the type object `type_expr`: what a declaration or a callable
    type's function (a dependency, a constructor, an intrinsic) is in host code; lowered into a target body it is
    the empty value of that type, callable there."""
    return e.call(e.mb.eval_lower_empty(), e.mb.as_(type_expr, ty(e)))


def is_wrapper(e, xx_, value):
    """Whether the `eval.value` `value` is a lowering wrapper (`eval.lower_empty`): a constant whose dynamic form is
    `types.lower_empty`."""
    return and_b(
        e,
        has_b(e, xx_, value_type(e, value), asp_iface(e, "const_dynamic")),
        is_equal(
            e,
            xx_,
            e.mb.types_lower_empty(),
            bim(
                e,
                asp_iface(e, "const_dynamic"),
                "dynamic_form",
                lookup_v(e, xx_, value_type(e, value), asp_iface(e, "const_dynamic")),
                xx_,
            ),
        ),
    )


def wrap_type(e, value):
    """The type a lowering wrapper `value` (an `eval.value` holding `eval.lower_empty`) names; another value is a
    panic (host code hands wrappers around, never their empties)."""
    return e.fld(
        e.call(
            e.mb.must_reinterpret(),
            e.tup(
                e.fld(e.call(e.mb.must_reinterpret(), e.tup(value, voc_t(e))), "data"),
                e.mb.types_lower_empty(),
            ),
        ),
        "type",
    )


def no_cast_from(e):
    return e.mb.as_(e.b(False), bool_t(e))


def cast_from_panic(e):
    return e.mb.panic(e.s("cast_from unreachable"))


def def_empty_binding(e, x, obj, desc):
    """A binding of an empty value: using it yields the empty value of the stored type, dropping it is nothing."""
    def_obj(e, x, obj, desc, e.rec(p("ty", ty(e))))
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_binding(),
            p(
                "use",
                ok_cve(
                    e,
                    cv_of(
                        e,
                        code_none(e, loc(e)),
                        e.call(e.eval_builtin("value_empty"), in_(e, "ty")),
                    ),
                ),
            ),
            p("drop", e.eresult_ok(e.mb.types_code(), code_none(e, loc(e)))),
            p("fork", outer(e)),
            p("merge", e.eresult_ok(e.mb.eval_binding(), outer(e))),
        )
    )


def bind_empty(e, binding_obj):
    """Aspect `bind` of a type whose values are empty: the binding holds the type."""
    return e.eresult_ok(
        e.mb.types_bind_result(),
        e.call(
            e.mb.eval_bind_result(),
            e.rec(
                p("code", code_none(e, loc(e))),
                p("binding", mk(e, binding_obj, p("ty", outer(e)))),
            ),
        ),
    )


def unique_t(e):
    return e.mb.types_unique()


def fresh_unique(e):
    """A fresh identity. Definitions and dependencies are keyed by one, never by a name: names are hints."""
    return e.call(e.eval_builtin("fresh_unique"), e.tup())


def def_record(e, x, obj, desc, fields):
    """A host object type `obj` holding the record `fields` ((name, type) pairs), each field read by an accessor method
    of its name."""
    def_obj(e, x, obj, desc, e.rec(*[p(n, t_) for n, t_ in fields]))
    for n, t_ in fields:
        accessor(e, x, obj, n, t_)


def module_defs_methods(e, x, mod, defobj):
    """On a target module holding `defs` (a list of `defobj`) and counting with `fresh_n`: `mint(hint)` yields a
    fresh module-unique symbol name `<ident>.<n>` (the hint only makes the output readable, so two definers with one
    hint never collide); and `def_ref`/`def_add` (`module_defs_lookup`)."""
    method(
        e,
        x,
        mod,
        "mint",
        str_(e),
        str_(e),
        e.cat(
            ident_of(e, e.v("arg")),
            e.s("."),
            to_str(e, e.call_m(outer(e), "fresh_n", e.tup())),
        ),
    )
    module_defs_lookup(e, x, mod, defobj)


def module_defs_lookup(e, x, mod, defobj):
    """On a target module holding `defs` (a list of `defobj`): `def_ref(id)` yields the symbol defined for `id`,
    none when the module has none; and `def_add({id, ref})` records one, yielding `ref`.
    """
    method(
        e,
        x,
        mod,
        "def_ref",
        unique_t(e),
        e.call(e.mb.types_option(), str_(e)),
        e.seq(
            e.let("hit", e.rec(p("v", e.opt_none(str_(e))))),
            e.foreach(
                in_(e, "defs"),
                "d0",
                e.if_only(
                    e.eq(e.call_m(e.v("d0"), "id", e.tup()), e.v("arg")),
                    e.mb.set(
                        e.fld(e.v("hit"), "v"),
                        e.opt_some(str_(e), e.call_m(e.v("d0"), "ref", e.tup())),
                    ),
                ),
            ),
            e.ret(e.fld(e.v("hit"), "v")),
        ),
    )
    method(
        e,
        x,
        mod,
        "def_add",
        e.rec(p("id", unique_t(e)), p("ref", str_(e))),
        str_(e),
        e.seq(
            push(
                e,
                in_(e, "defs"),
                mk(e, defobj, p("id", a(e, "id")), p("ref", a(e, "ref"))),
            ),
            e.ret(a(e, "ref")),
        ),
    )


def sym_of(e, hint, id_, sep="."):
    """The symbol of the identity `id_` (a unique): `<ident of hint><sep><ident of the unique's canonical text>`;
    unique across every compile, so a definition keeps its symbol wherever it is assembled. `sep` is the target's
    separator: `.` (llvm, wat), `$` for js (a valid identifier)."""
    return e.cat(
        ident_of(e, hint),
        e.s(sep),
        ident_of(e, e.call(e.eval_builtin("constkey_canonical"), e.mb.as_(id_, e.mb.types_constkey()))),
    )


def def_once(e, mod, id_, define):
    """On a target holding `module_defs` (glsl): the symbol `mod` defines for the identity `id_`: the one already
    recorded, else `define` (an expression yielding the new symbol) recorded under `id_`."""
    return e.match_of(
        e.call_m(mod, "def_ref", id_),
        "__d",
        None,
        p("some", e.v("__d")),
        p("none", e.call_m(mod, "def_add", e.rec(p("id", id_), p("ref", define)))),
    )


def ptr_at_method(e, x, obj, iface, label):
    """The pointer type `obj`'s one member, `at`: `p.at(i)` is the place of the `i`th element after `p` (`i` a
    constant or a runtime integer; the pointer interface `iface`'s `at_place`). A pointer has no fields: a pointee's
    field is reached through its element, `p.at(0).f`. The result borrows from the receiver as the receiver does."""
    meth = obj + "_at_meth"
    method_type(e, x, meth, label + " pointer at", fields=(p("ptr", ty(e)),), tracked=True)
    x.append(
        e.impl_interface(
            e.v(meth),
            asp_iface(e, "function"),
            p(
                "call",
                body(
                    e,
                    e.ret(
                        bim(
                            e,
                            lt(e, iface),
                            "at_place",
                            lookup_v(e, xx(e), in_(e, "ptr"), lt(e, iface)),
                            e.rec(
                                p("xx", xx(e)),
                                p("loc", loc(e)),
                                p("value", cv_of(e, cve_code(e, a(e, "function")), cve_value(e, recv_of(e)))),
                                p("key", a(e, "argument")),
                            ),
                        )
                    ),
                ),
            ),
            p("exception_type", e.option_type_lowered_none()),
        )
    )
    x.append(
        e.impl_interface(
            e.v(meth),
            e.fld(e.v("values"), "mkind_i"),
            p(
                "method_kinds",
                e.rec(
                    p("self", e.call(e.lower(e.fld(e.v("values"), "ms_inherit")), e.rec())),
                    p("result", e.call(e.lower(e.fld(e.v("values"), "mr_borrow")), e.rec())),
                ),
            ),
        )
    )
    method_fields(e, x, obj, [("at", meth, [p("ptr", outer(e))])])


def ptr_at(e, ptr, index):
    """The place of the `index`th element after the pointer `ptr` (`ptr.at(index)`: a pointer's one member)."""
    return e.call(e.fld(ptr, "at"), index)


def read_ref(e, cv):
    """eresult(cve): the value `cv` where nothing fixes its type (a named conversion's source, a pointer offset, an
    element index): a reference (values.atz's `under_i`: a borrow, the address of its place) cast to its under, which
    reads the place; any other value as it is."""
    ui = e.lower(e.fld(e.v("values"), "under_i"))
    return e.if_else(
        has_b(e, xx(e), cve_type(e, cv), ui),
        cast_value(e, xx(e), loc(e), bim0(e, ui, "under", lookup_v(e, xx(e), cve_type(e, cv), ui)), cv),
        ok_cve(e, cv),
    )


def named_conv(e, x, bind, name, src_ok, to_ok, make):
    """A named conversion as a const function `{value, to}`: `make(cv, to)` (an eresult(cve)) when the value's type
    satisfies `src_ok` and the constant type `to` satisfies `to_ok`, else an error naming both. The unsafe
    conversions (pointer to pointer, pointer to integer, integer to pointer) are these: `as` never does them.
    """
    const_fn(
        e,
        x,
        bind,
        name,
        body(
            e,
            e.let("argv", a(e, "argument")),
            e.if_only(
                e.not_(cve_has(e, e.v("argv"))),
                ret_m(e, err_cve(e, loc(e), name + ": argument has no value")),
            ),
            e.let("rk", lookup(e, xx(e), cve_type(e, e.v("argv")), asp_iface(e, "record"))),
            e.if_only(
                e.not_(e.fld(e.v("rk"), "is_some")),
                ret_m(e, err_cve(e, loc(e), name + ": argument must be {value, to}")),
            ),
            e.let(
                "fields",
                bim(
                    e,
                    asp_iface(e, "record"),
                    "take_fields",
                    e.fld(e.v("rk"), "value"),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p("value", cve_value(e, e.v("argv"))),
                    ),
                ),
            ),
            gather_let(e, "__nc"),
            part_opt(
                e,
                "__nc",
                "valuecv",
                cve_t(e),
                lambda fail: [
                    e.let("valuecv", unwrap_or(e, e.call_m(e.v("fields"), "get", e.s("value")), fail)),
                    e.if_only(e.not_(cve_has(e, e.v("valuecv"))), fail(name + ": value has no value")),
                ],
            ),
            part_opt(
                e,
                "__nc",
                "to",
                ty(e),
                lambda fail: const_type_arg(
                    e, name, unwrap_or(e, e.call_m(e.v("fields"), "get", e.s("to")), fail), "to", fail
                ),
            ),
            fail_gathered(e, "__nc", fail_ret(e)),
            part_value(e, "valuecv"),
            part_value(e, "to"),
            # a reference converts as the value of its place
            e.let("readcv", unwrap_cve_m(e, read_ref(e, e.v("valuecv")))),
            e.let("st", cve_type(e, e.v("readcv"))),
            e.if_only(
                e.not_(and_b(e, src_ok(e.v("st")), to_ok(e.v("to")))),
                ret_m(
                    e,
                    err_cve(
                        e,
                        loc(e),
                        e.cat(
                            e.s(name + ": no conversion from "),
                            ty_desc(e, e.v("st")),
                            e.s(" to "),
                            ty_desc(e, e.v("to")),
                        ),
                    ),
                ),
            ),
            e.ret(make(e.v("readcv"), e.v("to"))),
        ),
    )


def alloc_or_trap(e, alloc, to_int, int_ty, trap):
    """`alloc` (a pointer expression) when it is not null, else `trap` (a statement): `to_int` is the target's
    `ptr_to_int` and `int_ty` its address-sized integer type, both resolved for the staging depth. Allocation failure
    is never a value to handle: nothing in the language can recover from it."""
    return e.mb.labeled(
        "alloc",
        e.seq(
            e.let("__p", alloc),
            e.if_only(e.eq(conv(e, to_int, e.v("__p"), int_ty), e.n(0)), trap),
            e.mb.return_to("alloc", e.v("__p")),
        ),
    )


def conv(e, fn, value, to):
    """A call of a named conversion `fn` (`ptr_cast`, `ptr_to_int`, `int_to_ptr`, `fn_to_ptr`, resolved for the
    caller's staging depth) of `value` to the type `to`."""
    return e.call(fn, e.rec(p("value", value), p("to", to)))


def dep_type(e, x, obj, desc, fields, h_fn, with_argument, binding_obj, exception_type=None, uncalled=()):
    """A dependency as a callable type: its function value (its empty, what the dependency's lowering wrapper
    lowers to in a target body) calls the host function `h_fn` with the stored `fields` (name first) after its
    identity `id` (a fresh unique the constructor mints: two dependencies are the same only when they are the same
    instance, never because their names agree), and the call's argument when `with_argument`. The interface
    `<obj>_m` reads every field, so a target can define the dependency without calling it (a function reference).
    `exception_type` is the function aspect's `exception_type` expression over the fields (what a call of the
    dependency throws, so the caller guards it; none by default). The fields named in `uncalled` are not given to
    `h_fn` (what only the dependency's definition reads).
    """
    fields = [("id", unique_t(e))] + list(fields)
    def_iface(e, x, obj + "_m", *[p(f, ft) for f, ft in fields])
    def_obj(e, x, obj, desc, e.rec(*[p(f, ft) for f, ft in fields]))
    x.append(e.impl_interface(e.v(obj), t(e, obj + "_m"), *[p(f, in_(e, f)) for f, _ in fields]))
    self_type(
        e,
        x,
        obj,
        e.cat(e.s(desc + " "), in_(e, "name")),
        e.aspect_dispatch(asp_id(e, "function"), asp_id(e, "bind"), lv(e, obj + "_m_id")),
        no_cast_from(e),
        cast_from_panic(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), obj + "_m"),
                    e.eq(in_(e, "id"), acc(e, xx(e), a(e, "other"), obj + "_m", "id")),
                )
            ),
        ),
    )
    h_args = [p("xx", xx(e)), p("loc", loc(e))] + [p(f, in_(e, f)) for f, _ in fields if f not in uncalled]
    if with_argument:
        h_args.append(p("argument", a(e, "argument")))
    x.append(
        e.impl_interface(
            e.v(obj),
            asp_iface(e, "function"),
            p("call", body(e, e.ret(as_er(e, hf_rec(e, h_fn, *h_args), cve_t(e))))),
            p("exception_type", e.option_type_lowered_none() if exception_type is None else exception_type),
        )
    )
    x.append(e.impl_interface(e.v(obj), e.mb.eval_aspect_bind(), p("bind", bind_empty(e, binding_obj))))


def dep_declare_impl(e, x, obj, target, declare_fields, compile_body, declare_args=()):
    """The host functions `c_func_declare{name, params, ty}` (the function dependency `obj` without its body, as
    its lowering wrapper) and `c_func_impl{dep, body}` (its body given once, compiled then into the dependency's
    cell; the completed dependency, `dep` the wrapper; a second body is an error at it). A dependency used while
    unimplemented is found at assembly. `declare_fields` are the target's further fields of the dependency (its
    `cell` among them), as `c_func_declare` sets them; `compile_body(e, field)` the target's statements compiling
    the body into the cell, over the dependency's fields `field(name)` (`body` the one given); `declare_args` the
    target's further (name, type) arguments of `c_func_declare` (what `declare_fields` read with `a`)."""
    method(
        e,
        x,
        obj,
        "impl_body",
        e.mb.types_expr(),
        e.tup(),
        e.seq(
            *compile_body(e, lambda f_: e.v("arg") if f_ == "body" else in_(e, f_)),
            e.ret(e.tup()),
        ),
    )
    fn_def(
        e,
        x,
        target,
        "c_func_declare",
        e.rec(
            p("name", str_(e)),
            p("params", e.list_type(str_(e))),
            p("ty", ty(e)),
            *[p(n, t_) for n, t_ in declare_args],
        ),
        e.mb.eval_value(),
    )
    fn_impl(
        e,
        x,
        "c_func_declare",
        body(
            e,
            e.let("__fid", fresh_unique(e)),
            e.ret(
                lower_wrap(
                    e,
                    mk(
                        e,
                        obj,
                        p("id", e.v("__fid")),
                        p("name", a(e, "name")),
                        p("params", a(e, "params")),
                        p("ty", a(e, "ty")),
                        *declare_fields,
                    ),
                )
            ),
        ),
    )
    fn_def(
        e,
        x,
        target,
        "c_func_impl",
        e.rec(p("dep", e.mb.eval_value()), p("body", e.mb.types_expr())),
        e.mb.eval_value(),
    )
    fn_module_throws(e, "c_func_impl")
    not_dep = target + ": c_func_impl: dep must be a function dependency (c_func_declare)"
    dep_steps = [
        e.let(
            name,
            e.match_er(
                e.call(e.mb.reinterpret(), e.tup(e.v("dloc"), value, type_)),
                "__s",
                e.v("__s"),
                module_fail(e, e.v("dloc"), not_dep),
            ),
        )
        for name, value, type_ in [
            ("dvoc", a(e, "dep"), voc_t(e)),
            ("dle", e.fld(e.v("dvoc"), "data"), e.mb.types_lower_empty()),
            ("d", e.fld(e.v("dle"), "type"), e.lower(t(e, obj))),
        ]
    ]
    fn_impl(
        e,
        x,
        "c_func_impl",
        body(
            e,
            e.let("dloc", e.call(e.eval_builtin("expr_loc"), a(e, "body"))),
            # `dep` must be this target's function dependency: each step of unwrapping it is an error at the body
            *dep_steps,
            e.let("dcell", bim0(e, e.lower(t(e, obj + "_m")), "cell", e.v("d"))),
            e.if_only(
                or_b(
                    e,
                    e.fld(e.call_m(e.v("dcell"), "unit", e.tup()), "is_some"),
                    e.not_(e.eq(e.fld(e.call_m(e.v("dcell"), "errs", e.tup()), "len"), e.int_of(0))),
                ),
                module_fail(
                    e,
                    e.v("dloc"),
                    e.cat(
                        e.s(target + ": function dependency "),
                        bim0(e, e.lower(t(e, obj + "_m")), "name", e.v("d")),
                        e.s(" is implemented twice"),
                    ),
                ),
            ),
            e.call_m(e.v("d"), "impl_body", a(e, "body")),
            e.ret(a(e, "dep")),
        ),
    )


def exit_value_hook(e, is_target, carried, holds=False):
    """The target hook `exit_value`: a value of the target's (`is_target(cv)`, a Python function over the code value
    expression) leaving a block is carried to the block's landing (stored there, read back as the block's result),
    as `carried(cv)`: a stand-in (a declaration's, a global's) as the value it names, so the landing is typed with
    the base type; any other value (a constant, a host object) is the block's result itself, carried by nothing. On a
    target whose values can be borrows (`holds`), the carried value holds its borrow across the block's drops
    (values.atz's `carry`): the target's `exit` converts it to the landing's type after them, which the landing value
    then holds until it is consumed."""

    def ev(carries, cv):
        return e.eresult_ok(
            e.mb.types_exit_value(), e.call(e.mb.eval_exit_value(), e.rec(p("carries", carries), p("cv", cv)))
        )

    return p(
        "exit_value",
        body(
            e,
            e.if_only(e.not_(is_target(a(e, "cv"))), ret_m(e, ev(e.b(False), a(e, "cv")))),
            e.let("__cv2", carried(a(e, "cv"))),
            *(
                [
                    e.let(
                        "__cv3",
                        unwrap_m(
                            e,
                            e.call(
                                e.lower(e.fld(e.v("values"), "carry")),
                                e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v("__cv2"))),
                            ),
                            e.mb.types_exit_value(),
                        ),
                    )
                ]
                if holds
                else []
            ),
            e.ret(ev(e.not_(e.b(False)), e.v("__cv3" if holds else "__cv2"))),
        ),
    )


def arrive_value_hook(e):
    """The target hook `arrive_value`: a later arrival `cv` at a block's landing already typed `landing` (an
    `if`/`match` arm after the first valued one, a later `return`, the fall-through after a return) yields the
    landing's type from then on and the value converted to it, as values.atz's `land` decides (the arriving value's
    type's `land_i`: a borrow type knows a landing typed by an arrival that borrowed nothing; the conversion to
    `landing` otherwise)."""
    return p(
        "arrive_value",
        body(
            e,
            e.let(
                "__lv",
                unwrap_m(
                    e,
                    e.call(
                        e.lower(e.fld(e.v("values"), "land")),
                        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("landing", a(e, "landing")), p("cv", a(e, "cv"))),
                    ),
                    e.mb.types_arrive_value(),
                ),
            ),
            e.ret(
                e.eresult_ok(
                    e.mb.types_arrive_value(),
                    e.call(
                        e.mb.eval_arrive_value(),
                        e.rec(p("landing", e.fld(e.v("__lv"), "type")), p("cv", e.fld(e.v("__lv"), "cv"))),
                    ),
                )
            ),
        ),
    )


def can_cast_from_self(e):
    return body(e, e.ret(is_equal(e, xx(e), outer(e), src_type(e))))


def cast_from_self(e):
    return body(e, e.ret(ok_cve(e, a(e, "cv"))))


def record_host(e):
    """The `record` hook's record of parts none of which is the target's own value: the host record of the parts
    (`eval.record_value`). The builtin refuses a part holding a runtime value (a dynamic-target register); the
    `record` hook has no error channel, and none can reach a source target's hook: the hook's `xx` is the target's
    own context, whose scope is a fresh `eval.scope`/`scope_nested` over the target's bindings (never the dynamic
    scope's), and a register lowered into a staged body is lifted to a constant before the body runs under another
    target (`TargetDynamic.targetStage`). The refusal is a panic here for that reason."""
    return cv_of(
        e,
        a(e, "code"),
        e.match_er(
            e.call(e.eval_builtin("record_value"), e.rec(p("loc", loc(e)), p("fields", a(e, "fields")))),
            "__r",
            e.v("__r"),
            e.mb.panic(e.s("record: a runtime value among the parts of a host record")),
        ),
    )


def record_target(e, fields):
    """The cve of a record of the host cves `fields` (constkey -> eresult(cve)) made by the expression's target: the
    `record` method of `xx.target`, the path of a record literal, so its runtime parts bind and drop as a
    literal's."""
    return bim(
        e,
        e.mb.eval_target(),
        "record",
        e.fld(xx(e), "target"),
        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("code", code_none(e, loc(e))), p("fields", fields)),
    )


def structural_exits(e):
    return [
        p(
            "lower",
            body(
                e,
                e.ret(
                    ok_cve(
                        e,
                        cv_of(
                            e,
                            code_none(e, loc(e)),
                            # The lowering wrapper (`eval.lower_empty`, a constant object) lowers to the empty of
                            # the type it names; any other constant is itself.
                            e.match_er(
                                e.call(
                                    e.mb.reinterpret(),
                                    e.tup(loc(e), a(e, "value"), voc_t(e)),
                                ),
                                "__o",
                                e.match_er(
                                    e.call(
                                        e.mb.reinterpret(),
                                        e.tup(
                                            loc(e),
                                            e.fld(e.v("__o"), "data"),
                                            e.mb.types_lower_empty(),
                                        ),
                                    ),
                                    "__w",
                                    e.call(
                                        e.eval_builtin("value_empty"),
                                        e.fld(e.v("__w"), "type"),
                                    ),
                                    a(e, "value"),
                                ),
                                a(e, "value"),
                            ),
                        ),
                    )
                ),
            ),
        ),
        p("source_value", body(e, e.ret(ok_cve(e, a(e, "cv"))))),
        p("record", body(e, e.ret(record_host(e)))),
    ]


def ident_of(e, s):
    """`s` with every byte outside [A-Za-z0-9_] replaced by `_`: a name usable in emitted wat or llvm."""

    def in_range(n, lo, hi):
        return and_b(
            e,
            e.mb.operator_ge(n, num(e, ord(lo))),
            e.mb.operator_le(n, num(e, ord(hi))),
        )

    n = e.mb.as_(e.v("__b"), int_t(e))
    ok = or_b(
        e,
        or_b(e, in_range(n, "a", "z"), in_range(n, "A", "Z")),
        or_b(e, in_range(n, "0", "9"), e.eq(n, num(e, ord("_")))),
    )
    return e.mb.labeled(
        "ident",
        e.seq(
            e.let("__out", e.list_new(e.mb.types_byte())),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), s),
                "__b",
                e.if_else(
                    ok,
                    push(e, e.v("__out"), e.v("__b")),
                    e.foreach(
                        e.call(e.mb.eval_str_utf8(), e.s("_")),
                        "__u",
                        push(e, e.v("__out"), e.v("__u")),
                    ),
                ),
            ),
            e.mb.return_to(
                "ident",
                e.match_of(
                    e.call(e.eval_builtin("str_from_utf8"), e.v("__out")),
                    "__s",
                    None,
                    p("some", e.v("__s")),
                    p("none", e.mb.panic(e.s("ident_of: bytes are not valid UTF-8"))),
                ),
            ),
        ),
    )


def const_type_arg(e, label, cv, bind, fail=None):
    """Binds `bind` to the type the code-value `cv` holds, else errors out of the const function (`fail(message)`,
    the error result by default): a constant type value (its type has the `type` aspect; what `const_result` and
    `macro_types` yield too)."""
    fail = fail or fail_ret(e)
    return [
        e.let(bind + "_tk", lookup(e, xx(e), cve_type(e, cv), asp_iface(e, "type"))),
        e.if_only(
            e.not_(e.fld(e.v(bind + "_tk"), "is_some")),
            fail(
                e.cat(
                    e.s(label + ": " + bind + " must be a constant type, not a "),
                    ty_desc(e, cve_type(e, cv)),
                )
            ),
        ),
        e.let(
            bind,
            bim(
                e,
                asp_iface(e, "type"),
                "type",
                e.fld(e.v(bind + "_tk"), "value"),
                cve_value(e, cv),
            ),
        ),
    ]


ITERATOR_METHODS = ["iter", "step", "get"]


def unit_iterator_methods(e, x, obj, label, unit_value):
    """The iterator protocol of a stateless iterable type `obj` whose iteration never ends (`loop`): `iter` is the
    value itself, `step` always true (a constant: the loop's exit test folds away), `get` the unit `unit_value()`."""
    for name, result in [
        ("iter", lambda: cv_of(e, code_none(e, loc(e)), cve_value(e, recv_of(e)))),
        ("step", lambda: staged_in(e, e.b(True))),
        ("get", lambda: cv_of(e, code_none(e, loc(e)), unit_value())),
    ]:
        meth = obj + "_" + name + "_meth"
        method_type(e, x, meth, label + "." + name)
        x.append(
            e.impl_interface(
                e.v(meth),
                asp_iface(e, "function"),
                p("call", body(e, e.ret(ok_cve(e, result())))),
                p("exception_type", e.option_type_lowered_none()),
            )
        )
    method_fields(e, x, obj, [(name, obj + "_" + name + "_meth") for name in ITERATOR_METHODS])


def method_fields(e, x, obj, methods, when=None):
    """`field` on `obj` values: `methods` is a list of `(name, meth_obj)` or `(name, meth_obj, fields)`; the field
    `name` yields a bound method, a value of the callable type `meth_obj` (a `method_type`, made with the further
    `fields`) whose data is the receiver and whose call runs the operation; `when(name)`, when given, is a condition
    (over the type's fields) for the method to exist.
    """

    def cond(m):
        same = key_eq(e, a(e, "key"), m)
        return same if when is None else and_b(e, same, when(m))

    def bound(m):
        name, meth_obj, *extra = m
        return e.call(
            e.eval_builtin("value_empty"),
            mk(
                e,
                meth_obj,
                *(extra[0] if extra else ()),
                p("recv", cv_of(e, code_none(e, loc(e)), cve_value(e, a(e, "value")))),
            ),
        )

    x.append(
        e.impl_interface(
            e.v(obj),
            asp_iface(e, "field"),
            p(
                "field",
                body(
                    e,
                    *[
                        e.if_only(
                            cond(m[0]),
                            ret_m(
                                e,
                                ok_cve(e, cv_of(e, cve_code(e, a(e, "value")), bound(m))),
                            ),
                        )
                        for m in methods
                    ],
                    e.ret(err_cve(e, loc(e), e.cat(e.s("no field "), key_str(e, a(e, "key"))))),
                ),
            ),
        )
    )


def method_type(e, x, obj, desc, fields=(), desc_expr=None, tracked=False):
    """A bound method's type `obj`, one per method: a value of it is the method bound to its receiver `recv` (a code
    value) beside the further `fields`; callable (its `function` aspect is the caller's to implement). `desc_expr` is
    the type's description when it is not the constant `desc`. With `tracked`, the type also answers how the call
    borrows its receiver (values.atz's `mkind_i`, the caller's to implement too)."""
    def_obj(e, x, obj, desc, e.rec(*fields, p("recv", cve_t(e))))
    no = e.mb.as_(e.b(False), bool_t(e))
    self_type(
        e,
        x,
        obj,
        e.s(desc) if desc_expr is None else desc_expr,
        method_dispatch(e) if tracked else e.aspect_dispatch(asp_id(e, "function")),
        no,
        cast_to_panic(e),
        no,
        cast_to_panic(e),
        no,
    )


def conversion_method(e, x, obj, label, mod, op_, stmts):
    """The bound method type `obj` of a numeric conversion method `op_` on a register target (`label` names it in
    errors): its call takes the target type as the host local `to`, puts the receiver in a register of the module
    `mod` (`ssa`; the host local `v`, of type `st`) and runs `stmts`; a source and target kind none of them takes is
    the error."""
    method_type(e, x, obj, label + " conversion " + op_)
    x.append(
        e.impl_interface(
            e.v(obj),
            asp_iface(e, "function"),
            p(
                "call",
                body(
                    e,
                    gather_let(e, "__cm"),
                    part_opt(
                        e,
                        "__cm",
                        "to",
                        ty(e),
                        lambda fail: const_type_arg(e, label + " conversion", a(e, "argument"), "to", fail),
                    ),
                    part_opt(
                        e,
                        "__cm",
                        "v",
                        cve_t(e),
                        lambda fail: [
                            e.let(
                                "v",
                                unwrap_or(
                                    e,
                                    as_er(
                                        e,
                                        ssa(
                                            e,
                                            xx(e),
                                            loc(e),
                                            mod,
                                            cv_of(
                                                e,
                                                cve_code(e, a(e, "function")),
                                                cve_value(e, recv_of(e)),
                                            ),
                                        ),
                                        cve_t(e),
                                    ),
                                    fail,
                                ),
                            )
                        ],
                    ),
                    fail_gathered(e, "__cm", fail_ret(e)),
                    part_value(e, "to"),
                    part_value(e, "v"),
                    e.let("st", cve_type(e, e.v("v"))),
                    *stmts,
                    e.ret(
                        err_cve(
                            e,
                            loc(e),
                            e.cat(
                                e.s(label + ": no conversion " + op_ + " from "),
                                ty_desc(e, e.v("st")),
                                e.s(" to "),
                                ty_desc(e, e.v("to")),
                            ),
                        )
                    ),
                ),
            ),
            p("exception_type", e.option_type_lowered_none()),
        )
    )


def method_obj(obj, name):
    """The name of the bound method type of `obj`'s method `name` (`handle_type`)."""
    return obj + "_" + name + "_meth"


def is_const_expr(expr):
    """Whether the staged expression `expr` is a constant: a literal, a lowered value, or arithmetic over those."""
    ((kind, v),) = expr["variant"].items()
    if kind in ("literal", "lower"):
        return True
    if kind == "operator_binary":
        return is_const_expr(v["base"]) and is_const_expr(v["reference"])
    if kind == "operator_unary":
        return is_const_expr(v["base"])
    return False


def int_as(e, n, type_):
    """The integer expression `n` as the integer type `type_`: a constant casts (range-checked by the target), a
    runtime value wraps (`wrap`)."""
    if is_const_expr(n):
        return e.mb.as_(n, type_)
    return e.call(e.fld(n, "wrap"), type_)


def staged_in(e, expr):
    return unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), e.stage(expr)))


def codes(e, *codes):
    return unwrap_m(e, code_seq(e, *codes), e.mb.types_cve())


def zero_of(e, store_type):
    """The code value of the zero of `store_type` (values.atz's `zero_i`; the module binds `values`)."""
    return unwrap_cve_m(
        e,
        bim(
            e,
            e.lower(e.fld(e.v("values"), "zero_i")),
            "zero",
            e.fld(
                lookup(e, xx(e), store_type, e.lower(e.fld(e.v("values"), "zero_i"))),
                "value",
            ),
            e.rec(p("xx", xx(e)), p("loc", loc(e))),
        ),
    )


def retag_values(e, cv, typ):
    """The runtime value of `cv` (a variable reference: it is spliced twice) viewed as `typ` (values.atz's `retag`,
    implemented by the target's value objects), with the code of `cv`."""
    retag = e.lower(e.fld(e.v("values"), "retag"))
    return cv_of(
        e,
        cve_code(e, cv),
        bim(
            e,
            retag,
            "retag",
            e.call(e.mb.must_reinterpret(), e.tup(cve_value(e, cv), retag)),
            typ,
        ),
    )


def setter_get(e, setter):
    """The binding the handle `setter` (an `eval.binding_setter`) leads to in the current context, an option."""
    return bim(e, e.mb.builtin("eval", "binding_setter"), "get", setter, e.rec(p("xx", xx(e)), p("loc", loc(e))))


def self_v(e, type_field="pv"):
    """The handle value (the receiver `recv`) in a method body's staged code, as one of the handle's types."""
    return e.mb.as_(graft(e, e.v("recv")), e.lower(e.v(type_field)))


def taken_whole(e, hv, fail):
    """Statements: a value made of the converted value `hv` (a handle of its representation, a composite of its
    part: `hv` is that value's alone, no other derives from it) takes it as a call takes an argument (values.atz's
    `arg_hold`, released at once: the made value holds no borrow of its own, a borrow is tracked only as a value of
    its own type), so what the conversion made it hold (a borrow's reservation, lifetimes.atz's `cast_held`) ends; a
    conflicting live borrow leaves by `fail(errors)`."""
    return [
        e.let(
            "__hh",
            e.match_er(
                e.call(
                    e.lower(e.fld(e.v("values"), "arg_hold")),
                    e.rec(p("xx", xx(e)), p("loc", loc(e)), p("type", cve_type(e, hv))),
                ),
                "__hr",
                e.v("__hr"),
                fail(e.v("__hr")),
            ),
        ),
        e.let(
            "__hn",
            e.call(
                e.lower(e.fld(e.v("values"), "arg_release")),
                e.rec(p("xx", xx(e)), p("type", cve_type(e, hv)), p("id", e.v("__hh"))),
            ),
        ),
    ]


def handle_binding(e, x, obj, desc):
    """A binding of a handle value: the representation's binding (`inner`), whose uses are converted to the
    representation type (`rep`: what a use of the representation's binding holds as a value, a loaded borrow's
    reservation, ends there, and what the conversion made it hold ends as the handle takes it, `taken_whole`, as
    the handle's cast from it does) and retagged as the handle type (`ty`);
    assignments through it rebind the representation and wrap again."""
    bt = e.mb.eval_binding()
    st = e.mb.builtin("eval", "binding_setter")
    setter_obj = obj + "_s"
    def_obj(e, x, obj, desc, e.rec(p("inner", bt), p("ty", ty(e)), p("rep", ty(e))))
    accessor(e, x, obj, "inner", bt)
    def_obj(e, x, setter_obj, desc + " setter", e.rec(p("setter", st), p("ty", ty(e)), p("rep", ty(e))))

    def wrap(inner):
        return mk(e, obj, p("inner", inner), p("ty", in_(e, "ty")), p("rep", in_(e, "rep")))

    x.append(
        e.impl_interface(
            e.v(obj),
            bt,
            p(
                "use",
                use_then(
                    e,
                    bim(
                        e,
                        bt,
                        "use",
                        in_(e, "inner"),
                        e.rec(
                            p("xx", xx(e)),
                            p("loc", loc(e)),
                            p(
                                "setter",
                                mk(
                                    e,
                                    setter_obj,
                                    p("setter", a(e, "setter")),
                                    p("ty", in_(e, "ty")),
                                    p("rep", in_(e, "rep")),
                                ),
                            ),
                            p("code", a(e, "code")),
                        ),
                    ),
                    lambda u: e.mb.labeled(
                        "__hu",
                        e.seq(
                            e.let(
                                "__hc",
                                e.match_er(
                                    cast_value(e, xx(e), loc(e), in_(e, "rep"), u),
                                    "__hx",
                                    e.v("__hx"),
                                    e.mb.return_to("__hu", e.eresult_errs(cve_t(e), e.v("__hx"))),
                                ),
                            ),
                            *taken_whole(
                                e, e.v("__hc"), lambda errs: e.mb.return_to("__hu", e.eresult_errs(cve_t(e), errs))
                            ),
                            e.mb.return_to("__hu", ok_cve(e, retag_values(e, e.v("__hc"), in_(e, "ty")))),
                        ),
                    ),
                    cve_t(e),
                ),
            ),
            p(
                "drop",
                bim(
                    e,
                    bt,
                    "drop",
                    in_(e, "inner"),
                    e.rec(p("xx", xx(e)), p("loc", loc(e))),
                ),
            ),
            p("fork", wrap(bim0(e, bt, "fork", in_(e, "inner")))),
            p(
                "merge",
                body(
                    e,
                    e.let("inners", e.list_new(bt)),
                    e.foreach(
                        a(e, "others"),
                        "o",
                        e.push(
                            e.v("inners"),
                            e.call_m(reinterpret(e, e.v("o"), obj), "inner", e.tup()),
                        ),
                    ),
                    e.let(
                        "m",
                        unwrap_m(
                            e,
                            bim(
                                e,
                                bt,
                                "merge",
                                in_(e, "inner"),
                                e.rec(
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p("others", e.v("inners")),
                                ),
                            ),
                            bt,
                        ),
                    ),
                    e.ret(e.eresult_ok(bt, wrap(e.v("m")))),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v(setter_obj),
            st,
            p(
                "get",
                e.match_of(
                    setter_get(e, in_(e, "setter")),
                    "__g",
                    None,
                    p("none", e.opt_none(bt)),
                    p("some", e.opt_some(bt, e.call_m(reinterpret(e, e.v("__g"), obj), "inner", e.tup()))),
                ),
            ),
            p(
                "set",
                bim(
                    e,
                    st,
                    "set",
                    in_(e, "setter"),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p(
                            "new_binding",
                            mk(
                                e,
                                obj,
                                p("inner", a(e, "new_binding")),
                                p("ty", in_(e, "ty")),
                                p("rep", in_(e, "rep")),
                            ),
                        ),
                        p("drop_modified", a(e, "drop_modified")),
                    ),
                ),
            ),
        )
    )


def handle_binds(e, x, obj, under, binding_obj, desc):
    """`bind` and `initial_bind` of a handle type: the representation's, wrapped so uses keep the handle type."""
    br_t = e.mb.types_bind_result()
    bt = e.mb.eval_binding()

    def wrap(inner):
        return mk(e, binding_obj, p("inner", inner), p("ty", outer(e)), p("rep", in_(e, under)))

    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_bind(),
            p(
                "bind",
                body(
                    e,
                    e.let("ub", lookup(e, xx(e), in_(e, under), e.mb.eval_aspect_bind())),
                    e.if_only(
                        e.not_(e.fld(e.v("ub"), "is_some")),
                        ret_m(
                            e,
                            e.eresult_err(
                                br_t,
                                loc(e),
                                e.s(desc + ": the representation cannot be bound"),
                            ),
                        ),
                    ),
                    e.let(
                        "r",
                        unwrap_m(
                            e,
                            bim(
                                e,
                                e.mb.eval_aspect_bind(),
                                "bind",
                                e.fld(e.v("ub"), "value"),
                                e.rec(
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p("cv", retag_values(e, a(e, "cv"), in_(e, under))),
                                ),
                            ),
                            br_t,
                        ),
                    ),
                    e.ret(
                        e.eresult_ok(
                            br_t,
                            e.call(
                                e.mb.eval_bind_result(),
                                e.rec(
                                    p("code", e.fld(e.v("r"), "code")),
                                    p("binding", wrap(e.fld(e.v("r"), "binding"))),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_initial_bind(),
            p(
                "initial_bind",
                body(
                    e,
                    e.let(
                        "ui",
                        lookup(e, xx(e), in_(e, under), e.mb.eval_aspect_initial_bind()),
                    ),
                    e.if_only(
                        e.not_(e.fld(e.v("ui"), "is_some")),
                        ret_m(
                            e,
                            e.eresult_err(
                                bt,
                                loc(e),
                                e.s(desc + ": the representation cannot be a parameter"),
                            ),
                        ),
                    ),
                    e.let(
                        "r",
                        unwrap_m(
                            e,
                            bim(
                                e,
                                e.mb.eval_aspect_initial_bind(),
                                "initial_bind",
                                e.fld(e.v("ui"), "value"),
                                e.rec(
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p("slot", a(e, "slot")),
                                ),
                            ),
                            bt,
                        ),
                    ),
                    e.ret(e.eresult_ok(bt, wrap(e.v("r")))),
                ),
            ),
        )
    )


def handle_type(
    e,
    x,
    obj,
    iface,
    desc,
    fields,
    places,
    methods,
    under="pv",
    from_under=True,
    desc_expr=None,
    identity=None,
    ptr_cast=None,
    identity_eq=None,
    field=None,
    extra_dispatch=(),
    kinds=None,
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
    answered through `mkind_i`), else the methods are plain (their receiver is not tracked).
    """
    def_iface(e, x, iface, *fields)
    def_obj(e, x, obj, desc, e.rec(*fields))
    x.append(e.impl_interface(e.v(obj), t(e, iface), *[p(k, in_(e, k)) for k, _ in fields]))
    self_type(
        e,
        x,
        obj,
        desc_expr if desc_expr is not None else e.s(desc),
        e.mb.if_of(
            [
                (
                    e.eq(a(e, "key"), asp_id(e, "field")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), asp_id(e, "bind")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), asp_id(e, "initial_bind")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), lv(e, iface + "_id")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                *[(e.eq(a(e, "key"), key), e.opt_some(e.mb.types_aspect(), value)) for key, value in extra_dispatch],
            ],
            type_aspect(e, xx(e), in_(e, under), a(e, "key")),
        ),
        body(
            e,
            e.ret(
                (
                    or_b(
                        e,
                        is_equal(e, xx(e), outer(e), a(e, "source_type")),
                        is_equal(e, xx(e), in_(e, under), a(e, "source_type")),
                    )
                    if from_under
                    else is_equal(e, xx(e), outer(e), a(e, "source_type"))
                )
            ),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            # the representation value viewed as the handle (values.atz's one retag; a constant is refused), after its
            # own conversion to the representation type: a value of a type equal to it but not it (a loaded borrow
            # holding a reservation, lifetimes.atz) is consumed by its type, which ends what the value holds; the
            # handle takes the converted value (`taken_whole`), which ends what the conversion made it hold
            e.let("hv", unwrap_cve_m(e, cast_value(e, xx(e), loc(e), in_(e, under), a(e, "cv")))),
            *taken_whole(e, e.v("hv"), lambda errs: ret_m(e, e.eresult_errs(cve_t(e), errs))),
            e.ret(
                ok_cve(
                    e,
                    unwrap_cve_m(
                        e,
                        as_er(
                            e,
                            e.call(
                                e.lower(e.fld(e.v("values"), "retag_value")),
                                e.rec(
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p("cv", e.v("hv")),
                                    p("type", outer(e)),
                                ),
                            ),
                            cve_t(e),
                        ),
                    ),
                )
            ),
        ),
        # A handle casts to itself and to its representation (its identity is its own, so the representation type
        # does not take the handle for its own: the unwrapping is the handle's to do).
        body(e, e.ret(is_equal(e, xx(e), in_(e, under), a(e, "dest_type")))),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), a(e, "dest_type")),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.ret(ok_cve(e, retag_values(e, a(e, "cv"), in_(e, under)))),
        ),
        body(
            e,
            e.ret(
                has(e, xx(e), a(e, "other"), iface)
                if identity is None
                else and_b(
                    e,
                    has(e, xx(e), a(e, "other"), iface),
                    (is_equal if identity_eq is None else identity_eq)(
                        e,
                        xx(e),
                        in_(e, identity),
                        acc(e, xx(e), a(e, "other"), iface, identity),
                    ),
                )
            ),
        ),
    )
    handle_binding(e, x, obj + "_b", desc + " binding")
    handle_binds(e, x, obj, under, obj + "_b", desc)
    for m in methods:
        method_type(
            e,
            x,
            method_obj(obj, m),
            desc + "." + m,
            fields=[p("ht", ty(e))],
            tracked=kinds is not None,
        )
        if kinds is not None:
            self_k, result_k = kinds[m]
            x.append(
                e.impl_interface(
                    e.v(method_obj(obj, m)),
                    e.fld(e.v("values"), "mkind_i"),
                    p(
                        "method_kinds",
                        e.rec(
                            p(
                                "self",
                                e.call(
                                    e.lower(e.fld(e.v("values"), "ms_" + self_k)),
                                    e.rec(),
                                ),
                            ),
                            p(
                                "result",
                                e.call(
                                    e.lower(e.fld(e.v("values"), "mr_" + result_k)),
                                    e.rec(),
                                ),
                            ),
                        ),
                    ),
                )
            )

    def self_as(type_field):
        as_under = e.mb.as_(graft(e, a(e, "value")), e.lower(in_(e, under)))
        if type_field == under:
            return as_under
        if ptr_cast is None:
            raise ValueError(obj + ": places over " + type_field + " need the handle type's ptr_cast")
        return conv(e, e.lower(e.v("ptr_cast")), as_under, e.lower(in_(e, type_field)))

    if field is not None:
        x.append(
            e.impl_interface(
                e.v(obj),
                asp_iface(e, "field"),
                p("field", field),
            )
        )
    fixed_field = e.impl_interface(
        e.v(obj),
        asp_iface(e, "field"),
        p(
            "field",
            body(
                e,
                *([] if ptr_cast is None else [e.let("ptr_cast", ptr_cast)]),
                *[
                    e.if_only(
                        key_eq(e, a(e, "key"), name),
                        ret_m(e, ok_cve(e, staged_in(e, place(self_as)))),
                    )
                    for name, place in places.items()
                ],
                *[
                    e.if_only(
                        key_eq(e, a(e, "key"), m),
                        ret_m(
                            e,
                            ok_cve(
                                e,
                                cv_of(
                                    e,
                                    cve_code(e, a(e, "value")),
                                    e.call(
                                        e.eval_builtin("value_empty"),
                                        mk(
                                            e,
                                            method_obj(obj, m),
                                            p("ht", outer(e)),
                                            p(
                                                "recv",
                                                cv_of(
                                                    e,
                                                    code_none(e, loc(e)),
                                                    cve_value(e, a(e, "value")),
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
                e.ret(err_cve(e, loc(e), e.cat(e.s(desc + " has no field "), key_str(e, a(e, "key"))))),
            ),
        ),
    )
    if field is None:
        x.append(fixed_field)


def method_dispatch(e):
    """A tracked bound method type's aspects: its call (`function`) and how it borrows its receiver (values.atz's
    `mkind_i`)."""
    return e.mb.if_of(
        [
            (
                e.eq(a(e, "key"), asp_id(e, "function")),
                e.opt_some(e.mb.types_aspect(), outer(e)),
            ),
            (
                e.eq(a(e, "key"), e.lower(e.fld(e.v("values"), "mkind_id"))),
                e.opt_some(e.mb.types_aspect(), outer(e)),
            ),
        ],
        e.opt_none(e.mb.types_aspect()),
    )


class Fail:
    """How a host body leaves on an error: `fail(message)` (also `fail.msg`) with a message (a string or an
    expression), `fail.errs(errors)` with an errors list (`unwrap_or`). `aggregates`: its messages are compile
    errors, so independent parts (`const_arg`'s fields and elements) gather theirs and leave once with all of them;
    false when a message is no compile error (a misuse panic, a probe answering no)."""

    def __init__(self, msg, errs, aggregates):
        self.msg = msg
        self.errs = errs
        self.aggregates = aggregates

    def __call__(self, msg):
        return self.msg(msg)


def fail_ret(e):
    """The `fail` of a const function's host body: its error result."""
    return Fail(
        lambda msg: ret_m(e, err_cve(e, loc(e), msg)),
        lambda errs: ret_m(e, e.eresult_errs(e.mb.types_cve(), errs)),
        True,
    )


def fail_er(e, result_type, loc_):
    """The `fail` of a method yielding `eresult(result_type)`: its error result (a message at `loc_`)."""
    return Fail(
        lambda msg: ret_m(e, e.eresult_err(result_type, loc_, e.s(msg) if isinstance(msg, str) else msg)),
        lambda errs: ret_m(e, e.eresult_errs(result_type, errs)),
        True,
    )


def fail_collect(e, c, leave):
    """The `fail` of one independent part: its errors are added to the expr_err list `c` (see `fail_gathered`) and
    the part leaves by `leave` (a statement)."""

    def push_all(errs):
        return e.foreach(errs, "__ce", e.push(e.v(c), e.v("__ce")))

    return Fail(
        lambda msg: e.seq(_err_out(e, loc(e), msg, push_all), leave),
        lambda errs: e.seq(push_all(errs), leave),
        True,
    )


def err_push(e, c, msg):
    """Statements adding the compile error `msg` (expr or plain string, at the call's location) to the expr_err list
    `c` (see `gather_let`)."""
    return [_err_out(e, loc(e), msg, lambda errs: e.foreach(errs, "__ce", e.push(e.v(c), e.v("__ce"))))]


def gather_let(e, c):
    """The statement binding `c` to an empty expr_err list, gathering the errors of independent parts
    (`fail_collect`)."""
    return e.let(c, e.list_new(e.mb.builtin("types", "expr_err")))


def fail_gathered(e, c, fail):
    """The statement leaving by `fail` with the errors gathered in `c`, if any."""
    return e.if_only(e.not_(e.eq(e.fld(e.v(c), "len"), e.int_of(0))), fail.errs(e.v(c)))


def part_opt(e, c, bind, type_, stmts):
    """The statement binding `bind + "_o"` to an option of `bind`, the value of `type_` the statements `stmts(fail)`
    bind: none when they failed, their errors added to the expr_err list `c` (`fail` is their `fail_collect`). Read
    `bind_o.value` once `fail_gathered` passed."""
    label = bind + "_pv"
    fail = fail_collect(e, c, e.mb.return_to(label, e.opt_none(type_)))
    return e.let(
        bind + "_o",
        e.mb.labeled(label, e.seq(*stmts(fail), e.mb.return_to(label, e.opt_some(type_, e.v(bind))))),
    )


def part_value(e, bind):
    """`bind`'s value from its `part_opt` option (after `fail_gathered`)."""
    return e.let(bind, e.fld(e.v(bind + "_o"), "value"))


class Part:
    """One independent part of a `parts_each` loop: `fail` leaves the part, `block(*stmts)` is the part's body."""

    def __init__(self, fail, block):
        self.fail = fail
        self.block = block


def parts_each(e, fail, bind, loop):
    """Statements running `loop(part)` (a loop statement whose body is `part.block(...)`, its parts failing by
    `part.fail`): when `fail` aggregates, every part runs and the errors of all of them leave by `fail` together
    afterwards (an expr_err list `bind + "_ec"`, each part a block labeled `bind + "_pl"`); else the first failing
    part leaves by `fail` at once."""
    if not fail.aggregates:
        return [loop(Part(fail, e.seq))]
    c = bind + "_ec"
    label = bind + "_pl"
    return [
        gather_let(e, c),
        loop(Part(fail_collect(e, c, e.mb.return_label(label)), lambda *xs: e.mb.labeled(label, e.seq(*xs)))),
        fail_gathered(e, c, fail),
    ]


def fail_module(e):
    """The `fail` of module-level code (see `module_fail`): a misuse message is a panic, captured compile errors are
    thrown."""
    return Fail(
        lambda msg: e.mb.panic(e.s(msg) if isinstance(msg, str) else msg),
        e.mb.throw_,
        False,
    )


def fn_result_check(e, xx_, loc_, r, fail):
    """A host statement in a target's function compile: `r`, the body's result, leaves the function; a type that
    answers values.atz's `leaves_i` (a borrow of one of the function's own owned bindings refuses) is asked, and
    its errors leave by `fail(errs)` (the compile's error result)."""
    leaves_i = e.lower(e.fld(e.v("values"), "leaves_i"))
    return e.if_only(
        cve_has(e, r),
        e.if_only(
            has_b(e, xx_, cve_type(e, r), leaves_i),
            e.match_er(
                bim(
                    e,
                    leaves_i,
                    "leaves",
                    lookup_v(e, xx_, cve_type(e, r), leaves_i),
                    e.rec(p("xx", xx_), p("loc", loc_)),
                ),
                "__x",
                e.seq(),
                fail(e.v("__x")),
            ),
        ),
    )


def call_args(e, params, varargs, receiver):
    """Host statements of a callable type's `call`: the parameter types `params` indexed in `pmap` (`pn` their count),
    the call's argument split into `elems`: the one argument itself when there is one parameter (and no varargs),
    else the elements of the argument tuple; with `receiver` (a method reference: its argument is the flat tuple of
    the receiver and the arguments, the receiver its first parameter) always the elements; `st.i` counts the
    elements converted so far.
    """
    return [
        e.let("pmap", e.map_new(str_(e), ty(e))),
        e.let("pn", e.rec(p("v", e.int_of(0)))),
        e.foreach(
            params,
            "p",
            e.seq(
                e.call_m(
                    e.v("pmap"),
                    "put",
                    e.tup(to_str(e, e.fld(e.v("pn"), "v")), e.v("p")),
                ),
                e.incr(e.fld(e.v("pn"), "v")),
            ),
        ),
        e.let("elems", e.list_new(e.mb.types_cve())),
        e.let("argv", a(e, "argument")),
        e.let(
            "single",
            dfalse(e) if receiver else and_b(e, e.eq(e.fld(e.v("pn"), "v"), num(e, 1)), e.not_(varargs)),
        ),
        e.if_only(e.v("single"), push(e, e.v("elems"), e.v("argv"))),
        e.if_only(
            e.not_(e.v("single")),
            e.seq(
                e.if_only(
                    e.not_(cve_has(e, e.v("argv"))),
                    ret_m(e, err_cve(e, loc(e), "call argument has no value")),
                ),
                *tuple_elements_any(e, "call arguments must be a tuple", e.v("argv"), "targs"),
                e.foreach(e.v("targs"), "ec0", push(e, e.v("elems"), e.v("ec0"))),
            ),
        ),
        e.let("st", e.rec(p("i", e.int_of(0)))),
    ]


def fn_call_impl(
    e,
    x,
    obj,
    params,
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
    arg_fail = fail_collect(e, "__aec", e.mb.return_label("__al"))
    varargs_b = dfalse(e) if varargs is None else varargs
    # a variadic argument (past the parameters) is taken as an ssa value of the target; a target without variadic
    # calls has no `h_ssa`
    extra_arg = (
        []
        if varargs is None
        else [
            e.let(
                "v",
                unwrap_or(
                    e,
                    as_er(
                        e,
                        ssa(e, xx(e), loc(e), xmod(), e.v("ec1")),
                        cve_t(e),
                    ),
                    arg_fail,
                ),
            ),
            append_code(e.v("out"), cve_code(e, e.v("v"))),
            push(e, e.v("args"), val_of(e.v("v"))),
        ]
    )
    x.append(
        e.impl_interface(
            e.v(obj),
            asp_iface(e, "function"),
            p(
                "call",
                body(
                    e,
                    e.let("out", insts_new()),
                    # every argument is converted before any failure leaves: the errors of all of them (and of
                    # the callee), and of their count, are the call's
                    gather_let(e, "__aec"),
                    *callee,
                    e.let("args", e.list_new(val_t)),
                    e.let("holds", e.list_new(e.rec(p("type", e.mb.eval_type()), p("id", int_t(e))))),
                    *call_args(e, params, varargs_b, receiver),
                    e.foreach(
                        e.v("elems"),
                        "ec",
                        e.seq(
                            e.mb.labeled(
                                "__al",
                                e.seq(
                                    e.let(
                                        "ec1",
                                        boundary_arg(e, e.v("ec"), arg_fail) if boundary else e.v("ec"),
                                    ),
                                    e.if_only(
                                        e.mb.operator_lt(e.fld(e.v("st"), "i"), e.fld(e.v("pn"), "v")),
                                        e.seq(
                                            e.let(
                                                "v",
                                                unwrap_or(
                                                    e,
                                                    as_er(
                                                        e,
                                                        operand(
                                                            xx(e),
                                                            loc(e),
                                                            xmod(),
                                                            e.call_m(
                                                                e.v("pmap"),
                                                                "get",
                                                                to_str(e, e.fld(e.v("st"), "i")),
                                                            ),
                                                            e.v("ec1"),
                                                        ),
                                                        cve_t(e),
                                                    ),
                                                    arg_fail,
                                                ),
                                            ),
                                            append_code(e.v("out"), cve_code(e, e.v("v"))),
                                            push(e, e.v("args"), val_of(e.v("v"))),
                                            # a borrow passed is held for the call (`arg_hold`): every argument
                                            # borrow of the call coexists, so overlapping ones conflict
                                            e.let(
                                                "__ah",
                                                e.match_er(
                                                    e.call(
                                                        e.lower(e.fld(e.v("values"), "arg_hold")),
                                                        e.rec(
                                                            p("xx", xx(e)),
                                                            p("loc", loc(e)),
                                                            p("type", cve_type(e, e.v("v"))),
                                                        ),
                                                    ),
                                                    "__r",
                                                    e.mb.as_(e.v("__r"), int_t(e)),
                                                    arg_fail.errs(e.v("__r")),
                                                ),
                                            ),
                                            push(
                                                e,
                                                e.v("holds"),
                                                e.rec(p("type", cve_type(e, e.v("v"))), p("id", e.v("__ah"))),
                                            ),
                                        ),
                                    ),
                                    e.if_only(
                                        e.mb.operator_ge(e.fld(e.v("st"), "i"), e.fld(e.v("pn"), "v")),
                                        e.seq(
                                            e.if_only(
                                                e.not_(varargs_b),
                                                e.seq(
                                                    # the first argument past the parameters reports the count once
                                                    e.if_only(
                                                        e.eq(e.fld(e.v("st"), "i"), e.fld(e.v("pn"), "v")),
                                                        arg_fail("too many call arguments"),
                                                    ),
                                                    e.mb.return_label("__al"),
                                                ),
                                            ),
                                            *extra_arg,
                                        ),
                                    ),
                                ),
                            ),
                            e.incr(e.fld(e.v("st"), "i")),
                        ),
                    ),
                    e.if_only(
                        e.mb.operator_lt(e.fld(e.v("st"), "i"), e.fld(e.v("pn"), "v")),
                        e.seq(*err_push(e, "__aec", "too few call arguments")),
                    ),
                    # the call has all its arguments: their holds end (nothing is checked before it returns)
                    e.foreach(
                        e.v("holds"),
                        "__ho",
                        e.seq(
                            e.let(
                                "__hr",
                                e.call(
                                    e.lower(e.fld(e.v("values"), "arg_release")),
                                    e.rec(
                                        p("xx", xx(e)),
                                        p("type", e.fld(e.v("__ho"), "type")),
                                        p("id", e.fld(e.v("__ho"), "id")),
                                    ),
                                ),
                            )
                        ),
                    ),
                    fail_gathered(e, "__aec", fail_ret(e)),
                    *callee_bind,
                    # the arguments' loans end (theirs and their parts'): the call borrows them for its duration only
                    e.foreach(
                        e.v("elems"),
                        "__le",
                        e.seq(
                            e.let(
                                "__lend",
                                e.call(
                                    e.lower(e.fld(e.v("values"), "loans_end")),
                                    e.rec(p("xx", xx(e)), p("loc", loc(e)), p("type", cve_type(e, e.v("__le")))),
                                ),
                            )
                        ),
                    ),
                    e.if_only(
                        is_void(ret),
                        e.seq(
                            *call_void(),
                            ret_m(e, ok_cve(e, cv_no(e, code_of(e.v("out"))))),
                        ),
                    ),
                    *valued_stmts,
                    e.ret(ok_cve(e, cv_of(e, code_of(e.v("out")), valued_value))),
                ),
            ),
            p("exception_type", e.option_type_lowered_none() if exception_type is None else exception_type),
        )
    )


def boundary_arg(e, ec, fail=None):
    """A host import's argument: a borrow of an owned binding as its plain value (values.atz's `plain_i`; the one
    place a borrow becomes plain: the foreign call boundary, where tracking ends), any other reference as the value
    of its place (`read_ref`: a variadic argument has no parameter type to convert it), any other value as it is; a
    failing conversion leaves by `fail` (the error result by default).
    """
    plain_i = e.lower(e.fld(e.v("values"), "plain_i"))
    return e.if_else(
        has_b(e, xx(e), cve_type(e, ec), plain_i),
        unwrap_or(
            e,
            bim(
                e,
                plain_i,
                "plain",
                lookup_v(e, xx(e), cve_type(e, ec), plain_i),
                e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", ec)),
            ),
            fail or fail_ret(e),
        ),
        unwrap_or(e, read_ref(e, ec), fail or fail_ret(e)),
    )


def ssa(e, xx_, loc_, mod, cv):
    """The target's `h_ssa` on the code value `cv`: its value as a fresh ssa value of the module `mod`."""
    return hf_rec(e, "h_ssa", p("xx", xx_), p("loc", loc_), p("mod", mod), p("cv", cv))


def arms_state(e, *extra):
    """The arm state of an `if`/`match`/`try` hook (`st`): whether every arm so far ended (`ended`), whether one
    yielded a value (`has`, its type `ty`), whether one fell through without a value (`novalue`); `extra` fields are
    the target's."""
    return e.let(
        "st",
        e.rec(
            p("ended", dtrue(e)),
            p("has", dfalse(e)),
            p("novalue", dfalse(e)),
            p("ty", e.option_type_lowered_none()),
            *extra,
        ),
    )


def arms_valued(e, type_expr, *extra):
    """Statement: a valued arm types the result, the latest one winning: the compiler converts each valued arm after
    the first to the arms' landing so far (the target's `arrive_value`), whose type is the landing's from then on (a
    borrow landing typed by a first arm that borrowed nothing takes a later arm's borrow), so the last valued arm's
    type is the landing's. The `extra` statements run at the first valued arm alone (the arms' shared storage)."""
    return e.seq(
        e.if_only(
            e.not_(e.fld(e.v("st"), "has")),
            e.seq(*extra, e.mb.set(e.fld(e.v("st"), "has"), dtrue(e))),
        ),
        e.mb.set(e.fld(e.v("st"), "ty"), e.option_type_lowered_some(type_expr)),
    )


def arms_branch(e, cv_var, valued, valued_stmts, unvalued_stmts, fallthrough_stmts):
    """Statement: one arm's accounting over its result `cv_var`: `valued_stmts` when `valued` (the target emits the
    value into the result), else `unvalued_stmts` (an arm falling through without a value marks `novalue`); an arm
    that does not end marks the arms as not all ended, after `fallthrough_stmts`."""
    cv = e.v(cv_var)
    return e.seq(
        e.if_only(valued, e.seq(*valued_stmts)),
        e.if_only(
            e.not_(valued),
            e.seq(
                *unvalued_stmts,
                e.if_only(
                    e.not_(cve_ended(e, cv)),
                    e.mb.set(e.fld(e.v("st"), "novalue"), dtrue(e)),
                ),
            ),
        ),
        e.if_only(
            e.not_(cve_ended(e, cv)),
            e.seq(*fallthrough_stmts, e.mb.set(e.fld(e.v("st"), "ended"), dfalse(e))),
        ),
    )


def arms_no_else(e):
    """Statement: without an else arm the arms fall through, so a valued arm leaves some arms without a value."""
    return e.seq(
        e.mb.set(e.fld(e.v("st"), "ended"), dfalse(e)),
        e.if_only(e.fld(e.v("st"), "has"), e.mb.set(e.fld(e.v("st"), "novalue"), dtrue(e))),
    )


def arms_finish(e, code, what):
    """Statements ending an arms hook: every arm ended (the hook's code ends control), no arm valued (no value),
    some but not all valued (the error, `what` naming the construct); otherwise the target yields the result.
    """
    return [
        e.if_only(
            e.fld(e.v("st"), "ended"),
            ret_m(e, ok_cve(e, e.call(e.eval_builtin("codevalue_control_ended"), code))),
        ),
        e.if_only(e.not_(e.fld(e.v("st"), "has")), ret_m(e, ok_cve(e, cv_no(e, code)))),
        e.if_only(
            e.fld(e.v("st"), "novalue"),
            ret_m(
                e,
                err_cve(e, loc(e), what + ": some branches yield a value and some do not"),
            ),
        ),
    ]


def tuple_elements_any(e, label, cv, bind, fail=None):
    """Host statements binding `bind` to the list of the element code-values of the tuple `cv` (its record's parts
    keyed 0..n-1), else leaving the const function with the error `label` (`fail(message)`; the error result by
    default).
    """
    fail = fail or fail_ret(e)
    return [
        e.let(bind + "_tp", tuple_parts(e, xx(e), loc(e), cv)),
        e.if_only(e.not_(e.fld(e.v(bind + "_tp"), "is_some")), fail(label)),
        e.let(bind, e.list_new(e.mb.types_cve())),
        *parts_each(
            e,
            fail,
            bind,
            lambda part: e.foreach(
                e.fld(e.v(bind + "_tp"), "value"),
                bind + "_er",
                part.block(e.push(e.v(bind), unwrap_or(e, e.v(bind + "_er"), part.fail))),
            ),
        ),
    ]


def tuple_parts(e, xx_, loc_, cv):
    """Host expression: an option of the list of the parts of the code value `cv` keyed 0..n-1 (eresults of code
    values, in key order); none when `cv` has no record aspect or lacks one of those keys."""
    out_t = e.list_type(er_cve_t(e))
    return e.mb.labeled(
        "__tp",
        e.seq(
            e.let("__tprk", lookup(e, xx_, cve_type(e, cv), asp_iface(e, "record"))),
            e.if_only(e.not_(e.fld(e.v("__tprk"), "is_some")), e.mb.return_to("__tp", e.opt_none(out_t))),
            e.let(
                "__tpfs",
                bim(
                    e,
                    asp_iface(e, "record"),
                    "take_fields",
                    e.fld(e.v("__tprk"), "value"),
                    e.rec(p("xx", xx_), p("loc", loc_), p("value", cve_value(e, cv))),
                ),
            ),
            e.let("__tpl", e.list_new(er_cve_t(e))),
            count_let(e, "__tpi"),
            e.foreach(
                e.v("__tpfs"),
                "_",
                e.seq(
                    e.let("__tpk", index_key(e, e.fld(e.v("__tpi"), "v"))),
                    e.if_only(
                        e.not_(e.call_m(e.v("__tpfs"), "has", e.v("__tpk"))),
                        e.mb.return_to("__tp", e.opt_none(out_t)),
                    ),
                    e.push(e.v("__tpl"), e.call_m(e.v("__tpfs"), "get", e.v("__tpk"))),
                    e.incr(e.fld(e.v("__tpi"), "v")),
                ),
            ),
            e.mb.return_to("__tp", e.opt_some(out_t, e.v("__tpl"))),
        ),
    )


def tuple_types(e, xx_, ty_):
    """Host expression: an option of the list of the part types of the type `ty_` keyed 0..n-1 (in key order); none
    when `ty_` has no record aspect or lacks one of those keys."""
    out_t = e.list_type(ty(e))
    return e.mb.labeled(
        "__tt",
        e.seq(
            e.let("__ttrk", lookup(e, xx_, ty_, asp_iface(e, "record"))),
            e.if_only(e.not_(e.fld(e.v("__ttrk"), "is_some")), e.mb.return_to("__tt", e.opt_none(out_t))),
            e.let("__ttft", bim0(e, asp_iface(e, "record"), "field_types", e.fld(e.v("__ttrk"), "value"))),
            e.let("__ttl", e.list_new(ty(e))),
            count_let(e, "__tti"),
            e.foreach(
                e.v("__ttft"),
                "_",
                e.seq(
                    e.let("__ttk", index_key(e, e.fld(e.v("__tti"), "v"))),
                    e.if_only(
                        e.not_(e.call_m(e.v("__ttft"), "has", e.v("__ttk"))),
                        e.mb.return_to("__tt", e.opt_none(out_t)),
                    ),
                    e.push(e.v("__ttl"), e.call_m(e.v("__ttft"), "get", e.v("__ttk"))),
                    e.incr(e.fld(e.v("__tti"), "v")),
                ),
            ),
            e.mb.return_to("__tt", e.opt_some(out_t, e.v("__ttl"))),
        ),
    )


def tuple_elements(e, label, cv, bind, count):
    """`tuple_elements_any` for a tuple of exactly `count` elements."""
    return tuple_elements_any(e, label, cv, bind) + [
        count_let(e, bind + "_n"),
        count_loop(e, bind + "_n", e.v(bind)),
        e.if_only(
            e.not_(e.eq(e.fld(e.v(bind + "_n"), "v"), e.int_of(count))),
            ret_m(e, err_cve(e, loc(e), label)),
        ),
    ]


def handle_methods(
    e,
    x,
    obj,
    iface,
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
        result = method_body(name) if name in host else staged_in(e, method_body(name))
        x.append(
            e.impl_interface(
                e.v(method_obj(obj, name)),
                asp_iface(e, "function"),
                p(
                    "call",
                    body(
                        e,
                        e.let("recv", recv_of(e)),
                        *[e.let(f, acc(e, xx(e), in_(e, "ht"), iface, f)) for f, _ in fields],
                        *(() if prelude is None else prelude()),
                        *(method_prelude or {}).get(name, ()),
                        *call_result(e, result),
                    ),
                ),
                p("exception_type", e.option_type_lowered_none()),
            )
        )


# ---- Helpers shared by the wat and llvm targets (identical in both; the differing parts are parameters) ----

SIP_C = [
    (0x736F6D65, 0x70736575),
    (0x646F7261, 0x6E646F6D),
    (0x6C796765, 0x6E657261),
    (0x74656462, 0x79746573),
]


def er_cve_t(e):
    return e.call(e.mb.types_eresult(), cve_t(e))


def er_str_t(e):
    return e.call(e.mb.types_eresult(), str_(e))


def indexed(e, list_, elem_t, bind):
    """Statements binding `bind` to a map of the elements of `list_` (of `elem_t`) by their index as a string."""
    return [
        e.let(bind, e.map_new(str_(e), elem_t)),
        count_let(e, bind + "_i"),
        e.foreach(
            list_,
            bind + "_x",
            e.seq(
                e.call_m(
                    e.v(bind),
                    "put",
                    e.tup(to_str(e, e.fld(e.v(bind + "_i"), "v")), e.v(bind + "_x")),
                ),
                e.incr(e.fld(e.v(bind + "_i"), "v")),
            ),
        ),
    ]


def zip_lists(e, la, lb, va, vb, elem_t, *body_):
    """Iterates `la` and `lb` (of `elem_t` elements) in step: `va` and `vb` are the elements at the same index (lists
    have no index access, so the second list is keyed by position first)."""
    return e.seq(
        e.let("zm", e.map_new(str_(e), elem_t)),
        e.let("zi", e.rec(e.p("v", e.int_of(0)))),
        e.foreach(
            lb,
            "zb",
            e.seq(
                e.call_m(e.v("zm"), "put", e.tup(to_str(e, e.fld(e.v("zi"), "v")), e.v("zb"))),
                e.incr(e.fld(e.v("zi"), "v")),
            ),
        ),
        e.let("zj", e.rec(e.p("v", e.int_of(0)))),
        e.foreach(
            la,
            va,
            e.seq(
                e.let(vb, e.call_m(e.v("zm"), "get", to_str(e, e.fld(e.v("zj"), "v")))),
                *body_,
                e.incr(e.fld(e.v("zj"), "v")),
            ),
        ),
    )


def mapped(e, label, elem_t, items, var, f):
    """Host expression: a new list of `elem_t`, `items` each through `f` (over the bound `var`)."""
    acc_ = "__" + label
    return e.mb.labeled(
        label,
        e.seq(
            e.let(acc_, e.list_new(elem_t)),
            e.foreach(items, var, push(e, e.v(acc_), f(e.v(var)))),
            e.mb.return_to(label, e.v(acc_)),
        ),
    )


def reversed_codes(e, codes):
    """Statements binding `rcodes` to the codes `codes` (a list) last first."""
    return [
        *indexed(e, codes, code_t(e), "rcm"),
        e.let("rcodes", e.list_new(code_t(e))),
        e.let("ri", e.rec(e.p("v", e.fld(e.v("rcm_i"), "v")))),
        e.foreach(
            codes,
            "_",
            e.seq(
                e.mb.set(
                    e.fld(e.v("ri"), "v"),
                    e.mb.operator_sub(e.fld(e.v("ri"), "v"), e.int_of(1)),
                ),
                push(
                    e,
                    e.v("rcodes"),
                    e.call_m(e.v("rcm"), "get", to_str(e, e.fld(e.v("ri"), "v"))),
                ),
            ),
        ),
    ]


def index_key(e, i):
    return e.call(e.eval_builtin("constkey_int"), i)


def parts_new(e):
    return e.map_new(e.mb.types_constkey(), er_cve_t(e))


def append_code(e, out, code_tp):
    return hf_rec(e, "h_append", e.p("out", out), e.p("code", code_tp))


def retag_cv(e, cv, ty_, mod):
    return ok_cve(
        e,
        hf_rec(
            e,
            "h_retag",
            e.p("loc", loc(e)),
            e.p("mod", mod),
            e.p("cv", cv),
            e.p("ty", ty_),
        ),
    )


def host_op_cve(e, host_fn, mod, *fields):
    """The host function `host_fn` over the module `mod` and `fields` (with `xx` and `loc`), as an operation's body:
    its code value, its captured errors raised."""
    return as_er(
        e,
        hf_rec(e, host_fn, e.p("xx", xx(e)), e.p("loc", loc(e)), e.p("mod", mod), *fields),
        cve_t(e),
    )


def fn_def_fields(e, mod, name, params, ty_, body_):
    """The fields of a target's function definition const function (`func_fn` and its kin): the module `mod`, the
    name, the parameter names `params`, the function type `ty_` and the body `body_`, staged."""
    return [
        e.p("mod", mod),
        e.p("name", e.s(name)),
        e.p("params", e.tup(*[e.s(pn) for pn in params])),
        e.p("ty", ty_),
        e.p("body", e.stage(body_)),
    ]


def hostop_body(e, host_fn, op_, mod, *extra):
    """A binary operator's body on a register target: the host function `host_fn` over the module `mod`, the
    operator's type (`ty`, the self type), the operation `op_` and the two operands, plus the `extra` fields.
    """
    return hf_rec(
        e,
        host_fn,
        e.p("xx", xx(e)),
        e.p("loc", loc(e)),
        e.p("mod", mod),
        e.p("ty", outer(e)),
        e.p("op", op_),
        e.p("a", a(e, "base")),
        e.p("b", a(e, "reference")),
        *extra,
    )


def binop_body(e, op_, mod):
    return hostop_body(e, "h_binop", op_, mod, e.p("res", outer(e)))


def cmp_body(e, op_, mod):
    return hostop_body(e, "h_cmp", op_, mod)


IntSpec = namedtuple("IntSpec", ["name", "bits", "signed", "min", "max"])

# The integer types of the register targets (wat, llvm): name, width, signedness and range.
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


def int_fields(e, spec, bits):
    """The fields of an integer type object for `spec` (an `IntSpec`), its width the expression `bits`."""
    return [p("bits", bits), p("signed", e.b(spec.signed)), p("min", e.n(spec.min)), p("max", e.n(spec.max))]


def int_ty(e, obj, name):
    """The target's integer type object `obj` for the integer type `name` of `INT_SPECS`."""
    spec = int_spec(name)
    return mk(e, obj, *int_fields(e, spec, num(e, spec.bits)))


def int_is_bool(e):
    """Whether the integer type in a type body (`inner`) is the 1-bit one: the target's bool (what comparisons
    yield and `if` reads), a kind of its own, not an integer for conversions."""
    return e.eq(in_(e, "bits"), num(e, 1))


def int_can_cast_from(e, int_iface, type_iface):
    """The `can_cast_from` of a register target's integer type (`int_iface`: its integer aspect, `type_iface`: its
    target type aspect): itself; a constant of its kind (a bool constant to the bool, a number constant to the
    others); or another integer type itself (not a wrapper reading as one, nor the bool) whose range fits.
    """
    st = src_type(e)
    return or_b(
        e,
        is_equal(e, xx(e), outer(e), st),
        e.if_else(
            int_is_bool(e),
            has_b(e, xx(e), st, e.mb.eval_aspect_bool_const()),
            or_b(
                e,
                is_const(e, xx(e), st),
                and_b(
                    e,
                    has(e, xx(e), st, int_iface),
                    and_b(
                        e,
                        e.not_(e.eq(acc(e, xx(e), st, int_iface, "bits"), num(e, 1))),
                        and_b(
                            e,
                            is_equal(e, xx(e), st, acc(e, xx(e), st, type_iface, "ssa")),
                            and_b(
                                e,
                                e.mb.operator_ge(acc(e, xx(e), st, int_iface, "min"), in_(e, "min")),
                                e.mb.operator_le(acc(e, xx(e), st, int_iface, "max"), in_(e, "max")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def int_cast_from_const(e, st, literal):
    """The `cast_from` statements of a register target's integer type for a constant source of type `st` (the
    kinds `int_can_cast_from` accepts): a bool constant to the bool, a number constant (integral, in range) to the
    others, each the type's literal `literal(e, type, text)`."""
    cv = a(e, "cv")
    return [
        e.if_only(
            int_is_bool(e),
            ret_m(
                e,
                ok_cve(
                    e,
                    cv_of(
                        e,
                        cve_code(e, cv),
                        literal(
                            e,
                            outer(e),
                            e.if_else(
                                bim(
                                    e,
                                    e.mb.eval_aspect_bool_const(),
                                    "get",
                                    lookup_v(e, xx(e), st, e.mb.eval_aspect_bool_const()),
                                    cve_value(e, cv),
                                ),
                                e.dstr("1"),
                                e.dstr("0"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        e.if_only(
            is_const(e, xx(e), st),
            e.seq(
                e.let(
                    "d",
                    e.call(
                        e.eval_builtin("const_numeric_to_double"),
                        e.rec(e.p("xx", xx(e)), e.p("value", cve_value(e, cv))),
                    ),
                ),
                e.let("l", e.call_m(e.v("d"), "trunc", e.mb.types_long())),
                e.if_only(
                    e.not_(e.eq(e.call_m(e.v("l"), "to_float", e.types_double()), e.v("d"))),
                    ret_m(e, err_cve(e, loc(e), "integer literal is not integral")),
                ),
                e.if_only(
                    or_b(
                        e,
                        e.mb.operator_lt(e.v("d"), in_(e, "min")),
                        e.mb.operator_gt(e.v("d"), in_(e, "max")),
                    ),
                    ret_m(e, err_cve(e, loc(e), "integer literal out of range")),
                ),
                ret_m(
                    e,
                    ok_cve(
                        e,
                        cv_of(
                            e,
                            cve_code(e, cv),
                            literal(e, outer(e), to_str(e, e.v("l"))),
                        ),
                    ),
                ),
            ),
        ),
    ]


def xmod_of(e, target_obj, ret_inner=None):
    """The current module of the target `target_obj` from `arg.xx`, in a host body whose result is an eresult (of
    `ret_inner`, a code value by default): another target is that error."""
    if ret_inner is None:
        ret_inner = e.mb.types_cve()
    return e.call_m(
        unwrap_m(
            e,
            e.call(
                e.mb.reinterpret(),
                e.tup(loc(e), e.fld(xx(e), "target"), lt(e, target_obj)),
            ),
            ret_inner,
        ),
        "mod",
        e.tup(),
    )


def composite_type(e, tuple_obj, name_obj, elems, keys, held, named=None, impl=None):
    """A register target's composite type object `tuple_obj`; `named` (an option of `name_obj`, the declared record
    name type) and `impl` (whether the fields are given) default to an anonymous, complete one.
    """
    return mk(
        e,
        tuple_obj,
        p("elems", elems),
        p("keys", keys),
        p("held", held),
        p("named", named if named is not None else e.opt_none(lt(e, name_obj))),
        p("impl", impl if impl is not None else e.b(True)),
    )


def fn_const_type(e, lib, params, ret):
    """`lib.fn({params, ret})` at the module level: the function type over the type bindings named `params` and
    `ret`, for the target binding `lib`."""
    return e.call(
        e.fld(e.v(lib), "fn"),
        e.rec(p("params", e.tup(*[e.v(n) for n in params])), p("ret", e.v(ret))),
    )


def header_cell(e, h, index, slot_type, depth, cast_depth=None):
    """Cell `index` of the header at the pointer `h` (a `pv`), read through the pointer type bound as `slot_type`
    (`pi32` for an i32 cell, `ppv` for a pointer slot); the pointer types are host locals `depth` stages up, as is
    `ptr_cast` (or `cast_depth` up when it is bound elsewhere)."""
    cast_depth = depth if cast_depth is None else cast_depth
    return ptr_at(
        e,
        conv(
            e,
            up(e, e.v("ptr_cast"), cast_depth),
            e.mb.as_(h, up(e, e.v("pv"), depth)),
            up(e, e.v(slot_type), depth),
        ),
        e.n(index),
    )


def lib_func_impl(e, out, lib, name, body_):
    """The function dependency bound as `name` given its body (`lib.func_impl`, `lib` the target binding as an
    expression): the result of `body_` is returned; rebound as `name`."""
    out.append(
        e.let(
            name,
            e.call(
                e.fld(lib, "func_impl"),
                e.rec(p("dep", e.v(name)), p("body", e.stage(e.seq(e.ret(body_))))),
            ),
        )
    )


def lib_fn_t(e, lib, params, ret):
    """The function type `<lib>.fn({params, ret})` at module level over type bindings: `params` their names, `ret`
    the result's."""
    return e.call(e.fld(e.v(lib), "fn"), e.rec(p("params", e.tup(*[e.v(pn) for pn in params])), p("ret", e.v(ret))))


def lib_dep(e, out, lib, factory, name, params, ty_, body_):
    """A dependency `name` (bound in `out`) made by the target binding `lib`'s `factory` (`func_dep`, `coro_dep`;
    `lib` a module-level value): its parameters' names, its type `ty_` (an expression) and its body (an expression,
    staged here)."""
    out.append(
        e.let(
            name,
            e.call(
                e.fld(e.v(lib), factory),
                e.rec(
                    p("name", e.s(name)),
                    p("params", e.tup(*[e.s(pn) for pn in params])),
                    p("ty", ty_),
                    p("body", e.stage(body_)),
                ),
            ),
        )
    )


def lib_func_dep(e, out, lib, name, params, ty_, body_):
    """A function dependency (`lib_dep` over `func_dep`)."""
    lib_dep(e, out, lib, "func_dep", name, params, ty_, body_)


def lib_coro_dep(e, out, lib, name, params, ty_, body_):
    """A coroutine dependency (`lib_dep` over `coro_dep`)."""
    lib_dep(e, out, lib, "coro_dep", name, params, ty_, body_)


def cf_lib_module(e, top, label, name, body_fn, setup_lib):
    """The tail of a module whose one constant function `name` (`label` its qualified name) makes a library over its
    argument, the protocol setup of the module `setup_lib` (re-exported as `setup`): the definition set, the
    function declared and implemented over `body_fn(e)` (the body's host statements, binding the members it
    yields: llvm types, dependencies and coroutines, whose misuse is thrown to module-level code, so the function
    declares the module-level exception type; the record of the members, lowered, is its result), the module's
    record `{setup, <name>}`."""
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    top.append(e.let(name + "_b", e.call_m(e.v("d"), "const_func", e.s(label))))
    x, members = body_fn(e)
    top.append(
        e.call_m(
            e.v(name + "_b"),
            "impl",
            e.rec(
                p(
                    "impl_body",
                    e.stage(
                        body(
                            e,
                            *x,
                            ret_m(
                                e,
                                ok_cve(
                                    e,
                                    unwrap_cve_m(
                                        e,
                                        const_eval_in(
                                            e, xx(e), loc(e), e.stage(e.lower(e.rec(*[p(m, e.v(m)) for m in members])))
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
                p("exception_type", e.option_type_some(errs_t(e))),
                p("description", e.opt_none(e.mb.types_string())),
            ),
        )
    )
    top.append(e.finish(e.v("d")))
    top.append(e.ret(e.rec(p("setup", e.fld(e.v(setup_lib), "setup")), p(name, e.fld(e.v(name + "_b"), "func")))))


def composite_parts(e, cv, kind):
    """The parts of the code value `cv`, known to be a `kind` ("record": the map of field key, a constkey, to code
    value; a tuple's are keyed 0..n-1)."""
    assert kind == "record", kind
    return bim(
        e,
        asp_iface(e, "record"),
        "take_fields",
        lookup_v(e, xx(e), cve_type(e, cv), asp_iface(e, "record")),
        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("value", cve_value(e, cv))),
    )


def loaded_as(e, base_ty, cv, make):
    """Host expression: the code value `cv` cast to the type `base_ty` (a global's reference cast to its base loads
    it; a plain value is itself), then `make(value)`."""
    return e.mb.labeled(
        "c",
        e.seq(
            e.let("__pty", base_ty),
            e.let("__pv", unwrap_cve_m(e, cast_value(e, xx(e), loc(e), e.v("__pty"), cv))),
            e.mb.return_to("c", make(e.v("__pv"))),
        ),
    )


def h_set_whole(e, mod):
    """The set aspect's result storing the value whole into the target (the target's `h_set`, `mod` its module)."""
    return as_er(
        e,
        hf_rec(
            e,
            "h_set",
            e.p("xx", xx(e)),
            e.p("loc", loc(e)),
            e.p("mod", mod),
            e.p("ty", outer(e)),
            e.p("self", a(e, "target")),
            e.p("value", a(e, "value")),
        ),
        cve_t(e),
    )


def set_impl(e, x, obj, mod):
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_set(),
            e.p(
                "set",
                body(
                    e,
                    e.ret(h_set_whole(e, mod)),
                ),
            ),
        )
    )


def reference_value_impl(e, x, obj, slot, label, is_place, kept, slot_where):
    """The compiler's reference aspect (`eval.aspect_reference`) for the type `obj` of a target with the value model
    (docs/borrows-per-target-2026-11-20.md: reference semantics for objects, value semantics for what sits in a slot):
    a reference to an `obj` place is the place's value (`ref_type` is `obj` itself; the aspect's `is_place` is the
    predicate `is_place(cv)`; `make` the code value `cv` as it is: a value that is not a place, `is_place(cv)` false
    (a literal, a computed temporary), is the error; `read` the value). `write` reaches the place while the reference is still the place (the type's own set aspect); through a
    kept reference it is refused. `materialize` keeps the reference as `kept()` (an eresult(cve): the value, no longer
    the place): a shared reference, and a mutable one to an object reference (`slot` False); a mutable one to a slot
    value (`slot` True) is refused: kept, it would be an independent copy. `label` names the target in errors,
    `slot_where` where its slot values live."""
    code_t = e.mb.types_code()

    def not_place():
        return e.not_(is_place(a(e, "cv")))

    def kept_body():
        return body(e, e.ret(kept()))

    if slot:
        materialize = body(
            e,
            e.if_only(
                e.fld(reinterpret_opt(e, a(e, "kind"), e.mb.types_reference_kind_mut(), "__mk"), "is_some"),
                ret_m(
                    e,
                    err_cve(
                        e,
                        loc(e),
                        e.cat(
                            e.s(label + ": cannot keep a mutable reference to a "),
                            ty_desc(e, outer(e)),
                            e.s(" place: the value lives in its " + slot_where + ", a kept reference would be an"),
                            e.s(" independent copy"),
                        ),
                    ),
                ),
            ),
            e.ret(kept_body()),
        )
    else:
        materialize = kept_body()
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_reference(),
            p("ref_type", outer(e)),
            p("is_place", is_place(a(e, "cv"))),
            p(
                "make",
                e.if_else(
                    not_place(),
                    err_cve(
                        e,
                        loc(e),
                        e.cat(
                            e.s(label + ": a temporary "),
                            ty_desc(e, outer(e)),
                            e.s(" is not a place: it cannot be referenced"),
                        ),
                    ),
                    ok_cve(e, a(e, "cv")),
                ),
            ),
            p("read", ok_cve(e, a(e, "cv"))),
            p(
                "write",
                body(
                    e,
                    e.if_only(
                        not_place(),
                        ret_m(
                            e,
                            e.eresult_err(
                                code_t,
                                loc(e),
                                e.cat(
                                    e.s(label + ": cannot replace a "),
                                    ty_desc(e, outer(e)),
                                    e.s(" place through a kept reference"),
                                ),
                            ),
                        ),
                    ),
                    e.let(
                        "__ws",
                        unwrap_m(
                            e,
                            bim(
                                e,
                                e.mb.eval_aspect_set(),
                                "set",
                                e.fld(lookup(e, xx(e), outer(e), e.mb.eval_aspect_set()), "value"),
                                e.rec(
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p("target", a(e, "cv")),
                                    p("value", a(e, "value")),
                                ),
                            ),
                            code_t,
                        ),
                    ),
                    e.ret(e.eresult_ok(code_t, cve_code(e, e.v("__ws")))),
                ),
            ),
            p("materialize", materialize),
        )
    )


def bind_impl(e, x, obj, mod, binding):
    """The bind aspect storing the value into a fresh slot (`h_store_new`): `mod(ret)` is the target's module
    expression for a method whose result holds `ret`, `binding(r)` the target's binding object over the stored
    code value `r` (a variable reference)."""
    br_t = e.mb.types_bind_result()
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_bind(),
            e.p(
                "bind",
                body(
                    e,
                    e.let(
                        "r",
                        unwrap_m(
                            e,
                            as_er(
                                e,
                                hf_rec(
                                    e,
                                    "h_store_new",
                                    e.p("xx", xx(e)),
                                    e.p("loc", loc(e)),
                                    e.p("mod", mod(br_t)),
                                    e.p("cv", a(e, "cv")),
                                ),
                                cve_t(e),
                            ),
                            br_t,
                        ),
                    ),
                    e.ret(
                        e.eresult_ok(
                            br_t,
                            e.call(
                                e.mb.eval_bind_result(),
                                e.rec(
                                    e.p("code", cve_code(e, e.v("r"))),
                                    e.p("binding", binding(e.v("r"))),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def binding_impl(e, x, obj, use_body, drop_body):
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_binding(),
            e.p("use", use_body),
            e.p("drop", drop_body),
            e.p("fork", outer(e)),
            e.p("merge", e.eresult_ok(e.mb.eval_binding(), outer(e))),
        )
    )


def drop_reversed(e, xx_, loc_, cvs):
    """Statements appending to `out` the drops of the values `cvs` (code values whose code has run), last first,
    for those whose type has the drop aspect; every drop is made, and the errors of all failing ones leave the
    enclosing failing host function or `as_er` together."""
    return [
        *indexed(e, cvs, cve_t(e), "dqm"),
        gather_let(e, "dq_ec"),
        e.let("di", e.rec(e.p("v", e.fld(e.v("dqm_i"), "v")))),
        e.foreach(
            cvs,
            "_",
            e.seq(
                e.mb.set(
                    e.fld(e.v("di"), "v"),
                    e.mb.operator_sub(e.fld(e.v("di"), "v"), e.int_of(1)),
                ),
                e.let("dq", e.call_m(e.v("dqm"), "get", to_str(e, e.fld(e.v("di"), "v")))),
                e.if_only(
                    e.fld(
                        lookup(
                            e,
                            xx_,
                            cve_type(e, e.v("dq")),
                            drop_i(e),
                        ),
                        "is_some",
                    ),
                    e.match_er(
                        e.call(
                            e.mb.eval_drop_value(),
                            e.rec(
                                e.p("xx", xx_),
                                e.p("loc", loc_),
                                e.p(
                                    "cv",
                                    cv_of(
                                        e,
                                        code_none(e, loc_),
                                        cve_value(e, e.v("dq")),
                                    ),
                                ),
                            ),
                        ),
                        "__dr",
                        append_code(e, e.v("out"), e.v("__dr")),
                        e.foreach(e.v("__dr"), "__ce", e.push(e.v("dq_ec"), e.v("__ce"))),
                    ),
                ),
            ),
        ),
        e.if_only(e.not_(e.eq(e.fld(e.v("dq_ec"), "len"), e.int_of(0))), fail_errs(e, e.v("dq_ec"))),
    ]


def any_elem_drops(e_):
    """Inside a composite type's method: whether a component type of the tuple has the drop aspect (in the type's
    own aspect dispatch)."""
    return e_.mb.labeled(
        "d",
        e_.seq(
            e_.foreach(
                in_(e_, "elems"),
                "et",
                e_.if_only(
                    e_.fld(
                        lookup(
                            e_,
                            e_.fld(e_.v("arg"), "xx"),
                            e_.v("et"),
                            drop_i(e_),
                        ),
                        "is_some",
                    ),
                    e_.mb.return_to("d", e_.mb.as_(e_.b(True), bool_t(e_))),
                ),
            ),
            e_.mb.return_to("d", e_.mb.as_(e_.b(False), bool_t(e_))),
        ),
    )


def composite_exits(e):
    """`eval.target`'s `record`: a literal with a target value among its parts is the target's composite (the other
    parts held in its type); one with none stays the host record."""

    def compose(parts):
        return [
            e.let(
                "r",
                hf_rec(
                    e,
                    "h_compose",
                    e.p("xx", xx(e)),
                    e.p("loc", loc(e)),
                    e.p("mod", in_(e, "mod")),
                    e.p("code", a(e, "code")),
                    e.p("parts", parts),
                ),
            ),
            e.if_only(e.fld(e.v("r"), "is_some"), ret_m(e, e.fld(e.v("r"), "value"))),
            e.ret(record_host(e)),
        ]

    return [
        e.p(
            "record",
            body(
                e,
                *compose(a(e, "fields")),
            ),
        ),
    ]


def if_hook(e, arms_body):
    """The `if` hook over the target's `arms_body`."""
    return arms_body(
        e,
        [],
        a(e, "conditions"),
        dfalse(e),
        lambda br: [
            e.let("c0", e.fld(e.v(br), "condition")),
            e.let("b", e.fld(e.v(br), "body")),
        ],
        e.fld(a(e, "else"), "is_some"),
        lambda: [e.let("b", e.fld(a(e, "else"), "value"))],
    )


def match_hook(e, arms_body):
    """`match` over the target's `arms_body`: the base value's code runs once, then each case's test (an i1 code
    value from the type's `eval.aspect_union`) guards its body, which already binds the payload. The else arm is the
    fallback or, without one, the last case (the match is exhaustive, so it needs no test).
    """
    base = e.v("base")
    fb_some = e.fld(a(e, "fallback"), "is_some")
    pre = [
        e.let("base", a(e, "base")),
        e.if_only(
            e.not_(cve_has(e, base)),
            ret_m(e, err_cve(e, loc(e), "match: the value has no value")),
        ),
        append_code(e, e.v("out"), cve_code(e, base)),
        # The else arm's body: the fallback's, or the last case's.
        e.let("elseb", e.map_new(str_(e), e.mb.types_cve())),
        count_let(e, "nn"),
        count_loop(e, "nn", a(e, "cases")),
        e.let("ai", e.rec(e.p("v", e.int_of(0)))),
        e.foreach(
            a(e, "cases"),
            "cs",
            e.seq(
                e.incr(e.fld(e.v("ai"), "v")),
                e.if_only(
                    and_b(
                        e,
                        e.not_(fb_some),
                        e.eq(e.fld(e.v("ai"), "v"), e.fld(e.v("nn"), "v")),
                    ),
                    e.call_m(
                        e.v("elseb"),
                        "put",
                        e.tup(e.s("else"), e.fld(e.v("cs"), "body")),
                    ),
                ),
            ),
        ),
        e.if_only(
            fb_some,
            e.call_m(
                e.v("elseb"),
                "put",
                e.tup(e.s("else"), e.fld(a(e, "fallback"), "value")),
            ),
        ),
    ]
    return arms_body(
        e,
        pre,
        a(e, "cases"),
        e.not_(fb_some),
        lambda br: [
            e.let("c0", e.fld(e.v(br), "test")),
            e.let("b", e.fld(e.v(br), "body")),
        ],
        e.not_(dfalse(e)),
        lambda: [e.let("b", e.call_m(e.v("elseb"), "get", e.s("else")))],
    )


def value_aspects(e, x, obj, size_expr, hash_stage, zero_text, konst):
    """Implements values.atz's `size_i`, `eq_i`, `zero_i` (the constant `zero_text`, a text expression when given:
    `konst(e, type, text)` is the target's constant value) and (when `hash_stage` is given) `hash_i` for a type object:
    eq stages the type's own `==`; hash stages a 32-bit hash of the value `cv`."""
    x.append(e.impl_interface(e.v(obj), e.fld(e.v("values"), "size_i"), e.p("size", size_expr)))
    x.append(e.impl_interface(e.v(obj), e.fld(e.v("values"), "align_i"), e.p("align", size_expr)))
    if zero_text is not None:
        x.append(
            e.impl_interface(
                e.v(obj),
                e.fld(e.v("values"), "zero_i"),
                e.p(
                    "zero",
                    ok_cve(
                        e,
                        cv_of(
                            e,
                            code_none(e, a(e, "loc")),
                            konst(e, outer(e), zero_text),
                        ),
                    ),
                ),
            )
        )
    x.append(
        e.impl_interface(
            e.v(obj),
            e.fld(e.v("values"), "eq_i"),
            e.p(
                "eq",
                const_eval_in(
                    e,
                    a(e, "xx"),
                    a(e, "loc"),
                    e.stage(e.eq(graft(e, a(e, "a")), graft(e, a(e, "b")))),
                ),
            ),
        )
    )
    if hash_stage is not None:
        x.append(e.impl_interface(e.v(obj), e.fld(e.v("values"), "hash_i"), e.p("hash", hash_stage)))


def sip_i64(e, v):
    return e.mb.as_(e.n(v), e.lower(e.v("sh_i64")))


def sip_k(e, hi, lo):
    """A 64-bit constant from two 32-bit halves (host numbers are doubles)."""
    return e.mb.operator_or(e.mb.operator_shl(sip_i64(e, hi), e.n(32)), sip_i64(e, lo))


def sip_rotl(e, x, n):
    return e.mb.operator_or(e.mb.operator_shl(x, e.n(n)), e.mb.operator_ushr(x, e.n(64 - n)))


def sip_round(e):
    v = [e.v("v0"), e.v("v1"), e.v("v2"), e.v("v3")]
    add, xor = e.mb.operator_add, e.mb.operator_xor

    def s(i, expr):
        return e.mb.set(v[i], expr)

    return [
        s(0, add(v[0], v[1])),
        s(1, sip_rotl(e, v[1], 13)),
        s(1, xor(v[1], v[0])),
        s(0, sip_rotl(e, v[0], 32)),
        s(2, add(v[2], v[3])),
        s(3, sip_rotl(e, v[3], 16)),
        s(3, xor(v[3], v[2])),
        s(0, add(v[0], v[3])),
        s(3, sip_rotl(e, v[3], 21)),
        s(3, xor(v[3], v[0])),
        s(2, add(v[2], v[1])),
        s(1, sip_rotl(e, v[1], 17)),
        s(1, xor(v[1], v[2])),
        s(2, sip_rotl(e, v[2], 32)),
    ]


def siphash_body(e):
    """siphash13_u64(m, k0, k1) -> i32: SipHash-1-3 of the 8-byte message `m`, low 32 bits of the 64-bit result."""
    xor = e.mb.operator_xor
    return e.mb.labeled(
        "fn",
        e.seq(
            e.let("v0", xor(e.v("k0"), sip_k(e, *SIP_C[0]))),
            e.let("v1", xor(e.v("k1"), sip_k(e, *SIP_C[1]))),
            e.let("v2", xor(e.v("k0"), sip_k(e, *SIP_C[2]))),
            e.let("v3", xor(e.v("k1"), sip_k(e, *SIP_C[3]))),
            e.mb.set(e.v("v3"), xor(e.v("v3"), e.v("m"))),
            *sip_round(e),
            e.mb.set(e.v("v0"), xor(e.v("v0"), e.v("m"))),
            e.let("b", sip_k(e, 0x08000000, 0)),
            e.mb.set(e.v("v3"), xor(e.v("v3"), e.v("b"))),
            *sip_round(e),
            e.mb.set(e.v("v0"), xor(e.v("v0"), e.v("b"))),
            e.mb.set(e.v("v2"), xor(e.v("v2"), sip_i64(e, 255))),
            *sip_round(e),
            *sip_round(e),
            *sip_round(e),
            e.mb.return_to(
                "fn",
                e.call(
                    e.fld(
                        xor(xor(e.v("v0"), e.v("v1")), xor(e.v("v2"), e.v("v3"))),
                        "wrap",
                    ),
                    e.lower(e.v("sh_i32")),
                ),
            ),
        ),
    )


SIP_NAME = "siphash13_u64"
SIP_PARAMS = ["m", "k0", "k1"]


# ---- Relocatable functions: what the llvm, wasm and js builders share (docs/relocatable-functions.md) ----


def obj_value(e, obj_name, obj):
    """The object `obj` of the object type `obj_name` as an `eval.value` (a constant object value): a record field
    that refers to an object type defined after the record (a unit's needs, a cell's unit; the unit, needs and cell
    types form a cycle) is typed `eval.value` and holds one (`value_obj` reads it back)."""
    return e.call(e.eval_builtin("value_object_const"), e.rec(p("type", lt(e, obj_name)), p("data", obj)))


def value_obj(e, obj_name, value):
    """The object of the object type `obj_name` an `eval.value` made by `obj_value` holds."""
    return e.call(
        e.mb.must_reinterpret(),
        e.tup(e.fld(e.call(e.mb.must_reinterpret(), e.tup(value, voc_t(e))), "data"), lt(e, obj_name)),
    )


def unit_er_t(e):
    """`eresult(())`: the result of a step that only fails."""
    return e.call(e.mb.types_eresult(), e.tup())


def dep_cell(e, x, obj, desc):
    """A function dependency's cell `obj` `{id, name, unit, errs}`: made when the dependency is declared, holding its
    unit (as an `eval.value`, `obj_value`) once its body is compiled, or the body's compile errors (the
    dependency's first use fails with them); a body using the dependency records the cell, so one declared before it
    is implemented (mutual recursion) is found by the assembler, which reads the cells."""
    unit_t = e.call(e.mb.types_option(), e.mb.eval_value())
    def_obj(
        e,
        x,
        obj,
        desc,
        e.rec(p("id", unique_t(e)), p("name", str_(e)), p("unit", unit_t), p("errs", errs_t(e))),
    )
    accessor(e, x, obj, "id", unique_t(e))
    accessor(e, x, obj, "name", str_(e))
    accessor(e, x, obj, "unit", unit_t)
    accessor(e, x, obj, "errs", errs_t(e))
    method(
        e,
        x,
        obj,
        "set_unit",
        e.mb.eval_value(),
        e.tup(),
        e.seq(e.mb.set(in_(e, "unit"), e.opt_some(e.mb.eval_value(), e.v("arg"))), e.ret(e.tup())),
    )
    method(e, x, obj, "set_errs", errs_t(e), e.tup(), e.seq(e.mb.set(in_(e, "errs"), e.v("arg")), e.ret(e.tup())))


def cell_new(e, obj, id_, name):
    """A fresh cell (`dep_cell`'s `obj`) of the dependency `id_` named `name`: no unit, no errors yet."""
    return mk(
        e,
        obj,
        p("id", id_),
        p("name", name),
        p("unit", e.opt_none(e.mb.eval_value())),
        p("errs", e.list_new(e.mb.builtin("types", "expr_err"))),
    )


def use_cell_method(e, x, mod_obj, cell_obj, use_obj):
    """`use_cell{cell, loc}` on the builder `mod_obj`: the builder uses the dependency, recorded once per cell (by
    id, at the first use's `loc`) in its `uses` (the assembler reads the unit from the cell)."""
    method(
        e,
        x,
        mod_obj,
        "use_cell",
        e.rec(p("cell", t(e, cell_obj)), p("loc", loc_t(e))),
        e.tup(),
        e.seq(
            e.let("dup", e.rec(p("v", dfalse(e)))),
            e.foreach(
                in_(e, "uses"),
                "u0",
                e.if_only(
                    e.eq(
                        e.call_m(e.call_m(e.v("u0"), "cell", e.tup()), "id", e.tup()),
                        e.call_m(a(e, "cell"), "id", e.tup()),
                    ),
                    e.mb.set(e.fld(e.v("dup"), "v"), e.b(True)),
                ),
            ),
            e.if_only(
                e.not_(e.fld(e.v("dup"), "v")),
                push(e, in_(e, "uses"), mk(e, use_obj, p("cell", a(e, "cell")), p("loc", a(e, "loc")))),
            ),
            e.ret(e.tup()),
        ),
    )


def needs_gather(e, x, needs_obj, func_obj, target):
    """`gather{seen, ns, units}` on the needs type `needs_obj` (its units `func_obj`): these needs and, transitively,
    every needs reachable through the units' needs and the used cells' units, once each (`seen` by id), in `ns`;
    the units met (each symbol once) in `units`. A unit is taken with its own needs (its builder's: a function's
    child builder, a dependency's); a function's unit on its parent's list is reached through them. Fails
    (`eresult(())`) with every dependency used but never implemented, at its use (a library author's mistake only
    an application's assembly can find), or with the errors of its body when that failed to compile (kept on its
    cell by `c_func_impl`)."""

    def push_errs(errs):
        return e.foreach(errs, "__ce", e.push(e.v("__gc"), e.v("__ce")))

    def gather_into(needs):
        return e.match_er(e.call_m(needs, "gather", e.v("arg")), "__g", e.seq(), push_errs(e.v("__g")))

    method(
        e,
        x,
        needs_obj,
        "gather",
        e.rec(
            p("seen", e.list_type(unique_t(e))),
            p("ns", e.list_type(t(e, needs_obj))),
            p("units", e.list_type(t(e, func_obj))),
        ),
        unit_er_t(e),
        body(
            e,
            e.let("hit", e.rec(p("v", dfalse(e)))),
            e.foreach(
                a(e, "seen"),
                "s0",
                e.if_only(e.eq(e.v("s0"), in_(e, "id")), e.mb.set(e.fld(e.v("hit"), "v"), e.b(True))),
            ),
            e.if_only(e.fld(e.v("hit"), "v"), ret_m(e, e.eresult_ok(e.tup(), e.tup()))),
            push(e, a(e, "seen"), in_(e, "id")),
            push(e, a(e, "ns"), outer(e)),
            gather_let(e, "__gc"),
            e.foreach(
                in_(e, "funcs"),
                "u0",
                e.seq(
                    e.let("un", value_obj(e, needs_obj, e.call_m(e.v("u0"), "needs", e.tup()))),
                    e.if_only(
                        e.eq(e.call_m(e.v("un"), "id", e.tup()), in_(e, "id")), push(e, a(e, "units"), e.v("u0"))
                    ),
                    gather_into(e.v("un")),
                ),
            ),
            e.foreach(
                in_(e, "uses"),
                "c0",
                e.seq(
                    e.let("cell", e.call_m(e.v("c0"), "cell", e.tup())),
                    e.match_of(
                        e.call_m(e.v("cell"), "unit", e.tup()),
                        "uv",
                        None,
                        # (a body that failed to compile left its errors on the cell: those are the cause)
                        p(
                            "none",
                            e.if_else(
                                e.eq(e.fld(e.call_m(e.v("cell"), "errs", e.tup()), "len"), e.int_of(0)),
                                _err_out(
                                    e,
                                    e.call_m(e.v("c0"), "loc", e.tup()),
                                    e.cat(
                                        e.s(target + ": function dependency "),
                                        e.call_m(e.v("cell"), "name", e.tup()),
                                        e.s(" is used but never implemented"),
                                    ),
                                    push_errs,
                                ),
                                push_errs(e.call_m(e.v("cell"), "errs", e.tup())),
                            ),
                        ),
                        p(
                            "some",
                            gather_into(
                                value_obj(e, needs_obj, e.call_m(value_obj(e, func_obj, e.v("uv")), "needs", e.tup()))
                            ),
                        ),
                    ),
                ),
            ),
            fail_gathered(e, "__gc", Fail(None, lambda errs: ret_m(e, e.eresult_errs(e.tup(), errs)), True)),
            e.ret(e.eresult_ok(e.tup(), e.tup())),
        ),
    )


def render_gather(e, needs_obj, func_obj, result_t):
    """Statements opening a builder's `render` (an `eresult(result_t)` method): `seen`, `bs` (every needs met) and
    `units` (the functions to render) gathered from this builder's needs; the gather's errors are the render's."""
    return [
        e.let("seen", e.list_new(unique_t(e))),
        e.let("bs", e.list_new(lt(e, needs_obj))),
        e.let("units", e.list_new(lt(e, func_obj))),
        e.match_er(
            e.call_m(
                e.call_m(outer(e), "needs", e.tup()),
                "gather",
                e.rec(p("seen", e.v("seen")), p("ns", e.v("bs")), p("units", e.v("units"))),
            ),
            "__g",
            e.seq(),
            ret_m(e, e.eresult_errs(result_t, e.v("__g"))),
        ),
    ]


def builder_child(e, x, mod_obj, new_stmts):
    """`child(id)` on the builder `mod_obj`: a fresh builder of identity `id` (a function's body compiles into one of
    its own); `new_stmts(id)` the target's statements binding `m` to it."""
    method(e, x, mod_obj, "child", unique_t(e), t(e, mod_obj), e.seq(*new_stmts(e.v("arg")), e.ret(e.v("m"))))


@dataclass(frozen=True)
class DepCompile:
    """How a target compiles a function dependency into a unit (`dep_compile`): `unit_obj` the unit object's name
    (`lfunc`, `wfunc`, `jfunc`), `sep` the symbol separator (`sym_of`), `mod_new(e, field)` the statements binding
    `m`, a builder of the dependency's identity, `extra(e, field)` the target's further `func_at` fields."""

    unit_obj: str
    sep: str
    mod_new: object
    extra: object


def dep_compile(e, kind, field, fail):
    """Statements compiling a function dependency whose fields `field(name)` reads (its body given) the way `kind`
    (a `DepCompile`) says, storing the unit (the builder's one function) in its cell as an `eval.value`; `fail(errs)`
    is the statement run with the body's compile errors (storing them, or leaving)."""
    return [
        *kind.mod_new(e, field),
        e.match_er(
            e.call_m(
                e.v("m"),
                "func_at",
                e.rec(
                    p("sym", sym_of(e, field("name"), field("id"), kind.sep)),
                    p("name", field("name")),
                    p("params", field("params")),
                    p("ty", field("ty")),
                    p("body", field("body")),
                    *kind.extra(e, field),
                ),
            ),
            "__r",
            e.seq(
                e.let("__fs", e.call_m(e.v("m"), "funcs", e.tup())),
                e.if_only(
                    e.not_(e.eq(e.fld(e.v("__fs"), "len"), e.int_of(1))),
                    e.mb.panic(e.s("dep_compile: a dependency's builder holds exactly one unit")),
                ),
                e.call_m(
                    field("cell"), "set_unit", obj_value(e, kind.unit_obj, e.call_m(e.v("__fs"), "get", e.int_of(0)))
                ),
                e.seq(),
            ),
            fail(e.v("__r")),
        ),
    ]


def sip_fields(e, siphash_t, extra=()):
    """The SipHash dependency's fields (`dep_compile`, in a body binding `cell`): the module's identity and cell (its
    own cell is also the `sip` cell its builder is made with), its staged body, `siphash_t` the target's type of the
    function, `extra` the target's further fields."""
    return {
        "id": lv(e, "sip_fn_id"),
        "name": e.s(SIP_NAME),
        "params": e.list_new(str_(e), *[e.s(n) for n in SIP_PARAMS]),
        "ty": siphash_t,
        "body": e.stage(siphash_body(e)),
        "cell": e.v("cell"),
        "sip": e.v("cell"),
        **dict(extra),
    }


def sip_hash_dep(e, strict, *args, symbolic=False, **kw):
    """`sip_hash` over a target's function dependency: the module's identities (`sip_key_id`, `sip_fn_id`) and the
    builder's SipHash cell (`sipmod.sip_cell()`: the module's one, handed to every builder: see the design doc, the
    definitions level can construct no object and lowers no shared state); `strict` is the dependency's strict flag
    for a target that has one (None otherwise); `symbolic` for a target whose dependencies carry their symbol (`sym`,
    llvm)."""
    cell = e.call_m(e.v("sipmod"), "sip_cell", e.tup())
    return sip_hash(
        e,
        *args,
        key_id=lv(e, "sip_key_id"),
        fn_id=lv(e, "sip_fn_id"),
        dep_fields=(
            *([] if strict is None else [p("strict", e.b(strict))]),
            *([p("sym", sym_of(e, e.s(SIP_NAME), lv(e, "sip_fn_id")))] if symbolic else []),
            p("cell", cell),
            p("sip", cell),
        ),
        **kw,
    )


def sip_hash(e, to_i64, key_arg, siphash_t, xmod_must, key_lets, key_cv, key_id, fn_id, dep_fields=(), cv=None):
    """In a values.hash impl (host code): the argument `cv` (the method's by default; `cv` a host expression for
    another, a pointer's address converted on the host), converted to i64 by `to_i64(x)` in staged code, hashed by
    the SipHash dependency (its identity `fn_id`, its cell among `dep_fields`) under the module's key block (identity
    `key_id`); `key_arg` is the `alloc_dep` size/type field for that block, `siphash_t` the target's type of the hash
    function, `xmod_must` the module (a host function throwing its errors; bound as `sipmod`), `key_lets` statements
    over `keyp` (the key block's pointer) binding what `key_cv` retags to the cell type."""
    hashed = a(e, "cv") if cv is None else cv

    def key(i):
        return ptr_at(e, graft(e, e.v("keypc")), e.n(i))

    return as_er(
        e,
        e.mb.labeled(
            "h",
            e.seq(
                e.let("sipmod", xmod_must),
                e.let("siphash_t", siphash_t),
                e.let(
                    "keyp",
                    hf_rec(
                        e,
                        "h_allocdep_call",
                        e.p("xx", a(e, "xx")),
                        e.p("loc", a(e, "loc")),
                        e.p("id", key_id),
                        e.p("name", e.s("siphash_key")),
                        key_arg,
                    ),
                ),
                # The key block's pointer as the cell type (a retag: the block is the module's).
                *key_lets,
                e.let(
                    "keypc",
                    hf_rec(
                        e,
                        "h_retag",
                        e.p("loc", a(e, "loc")),
                        e.p("mod", xmod_must),
                        e.p("cv", key_cv),
                        e.p("ty", e.v("pi64")),
                    ),
                ),
                e.let(
                    "args",
                    must_ok(
                        e,
                        const_eval_in(
                            e,
                            a(e, "xx"),
                            a(e, "loc"),
                            e.stage(e.tup(to_i64(graft(e, hashed)), key(0), key(1))),
                        ),
                    ),
                ),
                e.mb.return_to(
                    "h",
                    hf_rec(
                        e,
                        "h_funcdep_call",
                        e.p("xx", a(e, "xx")),
                        e.p("loc", a(e, "loc")),
                        e.p("id", fn_id),
                        e.p("name", e.s(SIP_NAME)),
                        e.p("params", e.list_new(e.mb.types_string(), *[e.s(n) for n in SIP_PARAMS])),
                        e.p("ty", e.v("siphash_t")),
                        *dep_fields,
                        e.p("argument", e.v("args")),
                    ),
                ),
            ),
        ),
        cve_t(e),
    )


# ---- Shared by the llvm libraries ----

LLVM = "llvm"


def ptr_bytes(e):
    """Module-level: a pointer's bytes (the triple's address size, `usize`'s), the llvm target bound as `lib`."""
    return e.mb.operator_div(e.fld(e.v("lib"), "arch", "usize", "bits"), e.int_of(8))


class TargetLlvm:
    """What an llvm library's module takes from its target: the imports (the target and its allocator, the sibling
    libraries), the allocator and its size argument, null, the trap, the loop, element addresses, byte copies and
    fills. A library with more of its own subclasses it."""

    def imports(self, e, out, heap=False, libs=()):
        """The target module as `lib` (with the C library's core, its allocator, as `heap` when `heap`) and each of
        `libs` (a binding name) from `<name>-llvm.atz`."""
        out.append(e.let("lib", e.import_local("llvm", "llvm-ir-22.atz")))
        if heap:
            out.append(e.let("heap", e.import_local("libc", "libc-core.atz")))
        for name in libs:
            out.append(e.let(name, e.import_local(name, name + "-llvm.atz")))

    def null(self, e, depth, var="null_v"):
        """The null pointer in target code: the reference bound as `var` (`depth` up)."""
        return up(e, e.v(var), depth)

    def size(self, e, n, depth):
        """`n` as a size (`usize`, the triple's `size_t`: the allocator's and the byte operations' argument): a
        constant cast to it; a runtime value is one already."""
        if is_const_expr(n):
            return e.mb.as_(n, up(e, e.fld(e.v("lib"), "usize"), depth))
        return n

    def size_max(self, e, depth):
        """The largest size (`usize` with every bit set) in target code: -1 as `isize` wrapped to `usize` (a number
        literal holds no more than 2^53)."""
        return e.call(
            e.fld(e.mb.as_(e.n(-1), self.addr_int(e, depth)), "wrap"),
            up(e, e.fld(e.v("lib"), "usize"), depth),
        )

    def trap(self, e, depth):
        """A trap statement in target code: the target's trap (a lowering wrapper), called where it arrives lowered."""
        return e.call(up(e, e.fld(e.v("lib"), "trap"), depth), e.tup())

    def addr_int(self, e, depth):
        """The address-sized integer type: `isize` (the triple's)."""
        return up(e, e.fld(e.v("lib"), "isize"), depth)

    def loop(self, e, depth):
        """An infinite loop value: the intrinsic's declaration (a lowering wrapper, made at the module level) lowered
        into the body."""
        return up(e, e.fld(e.v("lib"), "loop"), depth)

    def malloc(self, e, n, depth):
        """`n` bytes from the heap, or a trap when the allocation fails."""
        return alloc_or_trap(
            e,
            e.call(up(e, e.fld(e.v("heap"), "malloc"), depth), self.size(e, n, depth)),
            up(e, e.v("ptr_to_int"), depth),
            self.addr_int(e, depth),
            self.trap(e, depth),
        )

    def free(self, e, ptr, depth):
        return e.call(up(e, e.fld(e.v("heap"), "free"), depth), ptr)

    def elem_ptr(self, e, base, idx, ptr_type):
        """The address of element `idx` of the array at `base`, as `ptr_type` (a pointer to the element type; the
        conversion name is a host local): the base viewed as `ptr_type`, `idx` elements on.
        """
        return e.mb.operator_add(conv(e, e.lower(e.v("ptr_cast")), base, ptr_type), idx)

    def mem_fill(self, e, dst, n, depth):
        """Zeroes `n` bytes at `dst`; a statement."""
        return self._mem_op(e, "memset", dst, e.n(0), n, depth)

    def mem_copy(self, e, dst, src, n, depth):
        """Copies `n` bytes from `src` to `dst`; a statement."""
        return self._mem_op(e, "memcpy", dst, src, n, depth)

    def _mem_op(self, e, heap_fn, dst, mid, n, depth):
        """The memory operation `(dst, mid, n)`: the allocator's function `heap_fn` with `n` as a size."""
        return e.call(
            up(e, e.fld(e.v("heap"), heap_fn), depth),
            e.tup(dst, mid, self.size(e, n, depth)),
        )


def argument_fields(e, label, bind):
    """Binds `bind` to the const function's argument record's fields."""
    return [
        e.let("argv", a(e, "argument")),
        e.if_only(
            e.not_(cve_has(e, e.v("argv"))),
            ret_m(e, err_cve(e, loc(e), label + ": argument has no value")),
        ),
        *record_fields(e, label, e.v("argv"), bind),
    ]


def layout_of(e, label, type_expr, bind, iface, method, noun, fail=None):
    """Binds `bind` to what values.atz's `iface` (`size_i`/`align_i`, with its `method`) answers for `type_expr`,
    else leaves by `fail(message)` (the error result by default; `noun` names it in the error)."""
    fail = fail or fail_ret(e)
    return [
        e.let(
            bind + "_k",
            lookup(e, xx(e), type_expr, e.lower(e.fld(e.v("values"), iface))),
        ),
        e.if_only(
            e.not_(e.fld(e.v(bind + "_k"), "is_some")),
            fail(e.cat(e.s(label + ": type "), ty_desc(e, type_expr), e.s(" has no " + noun + " aspect"))),
        ),
        e.let(
            bind,
            bim(
                e,
                e.lower(e.fld(e.v("values"), iface)),
                method,
                e.fld(e.v(bind + "_k"), "value"),
                xx(e),
            ),
        ),
    ]


def indent_of(e, items, depth):
    """Two spaces per nesting level up to `depth` (bounded by the count of `items`, a list expression)."""
    return e.seq(
        e.let("__pre", e.rec(e.p("v", e.dstr("")))),
        e.let("__k", e.rec(e.p("v", e.int_of(0)))),
        e.foreach(
            items,
            "_",
            e.seq(
                e.if_only(
                    e.mb.operator_lt(e.fld(e.v("__k"), "v"), depth),
                    e.mb.set(
                        e.fld(e.v("__pre"), "v"),
                        e.cat(e.fld(e.v("__pre"), "v"), e.s("  ")),
                    ),
                ),
                e.incr(e.fld(e.v("__k"), "v")),
            ),
        ),
        e.ret(e.fld(e.v("__pre"), "v")),
    )


def func_dep(e, h_func_dep, name, params, fn_t, body_):
    """Host expression: the function dependency `name` (a string expression) with the parameters `params`
    (Python strings), the type `fn_t` and the body `body_` (a staged body or a `types.expr` value) through the
    target's `h_func_dep` (a host-level expression of it). A body that does not compile makes a dependency whose
    first use fails with the body's errors."""
    return e.call(
        h_func_dep,
        e.rec(
            p("name", name),
            p("params", e.list_new(e.mb.types_string(), *[e.s(pn) for pn in params])),
            p("ty", fn_t),
            p("body", body_),
        ),
    )


def bind_fresh_impl(
    e,
    x,
    obj,
    convert,
    insts_new,
    append_code_,
    code_of,
    value_obj,
    fresh,
    decl,
    binding,
):
    """The bind aspect of a text target's type `obj`: a value already in a fresh variable of its own is the
    binding; anything else is declared into one. `convert(br_t)` converts the bound code value, `value_obj(v)` is
    the target's value object (with `temp` and `expr`), `fresh(br_t)` a fresh variable name, `decl(r, v, vo)` the
    declaring instruction, `binding(r)` the binding object; `insts_new`, `append_code_` and `code_of` are the
    target's instruction list helpers."""
    br_t = e.mb.types_bind_result()
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_bind(),
            e.p(
                "bind",
                body(
                    e,
                    e.let("v", convert(br_t)),
                    e.let("out", insts_new(e)),
                    append_code_(e, e.v("out"), cve_code(e, e.v("v"))),
                    e.let("vo", value_obj(e.v("v"))),
                    e.let("temp", e.call_m(e.v("vo"), "temp", e.tup())),
                    e.let(
                        "r",
                        e.if_else(
                            e.v("temp"),
                            e.call_m(e.v("vo"), "expr", e.tup()),
                            fresh(br_t),
                        ),
                    ),
                    e.if_only(
                        e.not_(e.v("temp")),
                        push(e, e.v("out"), decl(e.v("r"), e.v("v"), e.v("vo"))),
                    ),
                    e.ret(
                        e.eresult_ok(
                            br_t,
                            e.call(
                                e.mb.eval_bind_result(),
                                e.rec(
                                    e.p("code", code_of(e, e.v("out"))),
                                    e.p("binding", binding(e.v("r"))),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def value_type(e, value):
    return bim0(e, e.mb.eval_value(), "type", value)


def composite_shape_defs(e, x, target, held_t):
    """Declares the composite helpers `composite_shape_impls` implements (`target` the declaring module, `held_t` the
    type of a composite type's held constants): the part types by key, shape equality, and the source types and parts
    of a cast from any record."""
    keys_t = e.list_type(e.mb.types_constkey())
    types_t = e.map_type(e.mb.types_constkey(), ty(e))
    parts_t = e.map_type(e.mb.types_constkey(), er_cve_t(e))
    fn_def(
        e,
        x,
        target,
        "h_part_types",
        e.rec(
            e.p("keys", keys_t),
            e.p("elems", e.list_type(ty(e))),
            e.p("held", held_t),
        ),
        types_t,
    )
    fn_def(
        e,
        x,
        target,
        "h_same_shape",
        e.rec(e.p("xx", xx_t(e)), e.p("a", ty(e)), e.p("b", ty(e))),
        bool_t(e),
    )
    fn_def(
        e,
        x,
        target,
        "h_src_types",
        e.rec(e.p("xx", xx_t(e)), e.p("ty", ty(e))),
        e.call(e.mb.types_option(), types_t),
    )
    fn_def(
        e,
        x,
        target,
        "h_can_cast_parts",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("ty", ty(e)),
            e.p("src", types_t),
        ),
        bool_t(e),
    )
    fn_def(
        e,
        x,
        target,
        "h_src_parts",
        e.rec(e.p("xx", xx_t(e)), e.p("loc", loc_t(e)), e.p("cv", cve_t(e))),
        parts_t,
    )


def composite_parts_impl(e, x, obj):
    """The composite object type `obj` (a target's `lt_tuple`/`wt_tuple`: `elems`, `keys`, `held`, `named`, `impl`)
    implements values.atz's `parts_i`: its part types by key (`h_part_types`)."""
    x.append(
        e.impl_interface(
            e.v(obj),
            e.fld(e.v("values"), "parts_i"),
            p(
                "part_types",
                hf_rec(
                    e,
                    "h_part_types",
                    p("keys", in_(e, "keys")),
                    p("elems", in_(e, "elems")),
                    p("held", in_(e, "held")),
                ),
            ),
        )
    )


def composite_shape_impls(e, x, tuple_name, target):
    """The composite helpers shared by the targets' composite types (`tuple_name` the type's name, `target` the
    error prefix): the part types and parts by key, shape equality, the source types and parts
    of a cast from any record, and whether such a cast can convert; yields `part_types_of`, the host-call
    giving a composite type's part types."""
    fn_impl(
        e,
        x,
        "h_part_types",
        body(
            e,
            *indexed(e, a(e, "elems"), ty(e), "em"),
            e.let("out", e.map_new(e.mb.types_constkey(), ty(e))),
            count_let(e, "si"),
            e.foreach(
                a(e, "keys"),
                "k",
                e.if_else(
                    e.call_m(a(e, "held"), "has", e.v("k")),
                    e.call_m(
                        e.v("out"),
                        "put",
                        e.tup(
                            e.v("k"),
                            value_type(e, e.call_m(a(e, "held"), "get", e.v("k"))),
                        ),
                    ),
                    e.seq(
                        e.call_m(
                            e.v("out"),
                            "put",
                            e.tup(
                                e.v("k"),
                                e.call_m(e.v("em"), "get", to_str(e, e.fld(e.v("si"), "v"))),
                            ),
                        ),
                        e.incr(e.fld(e.v("si"), "v")),
                    ),
                ),
            ),
            e.ret(e.v("out")),
        ),
    )

    def part_types_of(ty_):
        return hf_rec(
            e,
            "h_part_types",
            e.p("keys", acc(e, a(e, "xx"), ty_, tuple_name, "keys")),
            e.p("elems", acc(e, a(e, "xx"), ty_, tuple_name, "elems")),
            e.p("held", acc(e, a(e, "xx"), ty_, tuple_name, "held")),
        )

    def bool_same(p_, q_):
        return or_b(e, and_b(e, p_, q_), and_b(e, e.not_(p_), e.not_(q_)))

    fn_impl(
        e,
        x,
        "h_same_shape",
        body(
            e,
            e.if_only(e.not_(has(e, a(e, "xx"), a(e, "b"), tuple_name)), ret_m(e, dfalse(e))),
            e.let("na", acc(e, a(e, "xx"), a(e, "a"), tuple_name, "named")),
            e.let("nb", acc(e, a(e, "xx"), a(e, "b"), tuple_name, "named")),
            e.if_only(
                or_b(e, e.fld(e.v("na"), "is_some"), e.fld(e.v("nb"), "is_some")),
                ret_m(
                    e,
                    and_b(
                        e,
                        and_b(e, e.fld(e.v("na"), "is_some"), e.fld(e.v("nb"), "is_some")),
                        e.eq(
                            e.call_m(e.fld(e.v("na"), "value"), "id", e.tup()),
                            e.call_m(e.fld(e.v("nb"), "value"), "id", e.tup()),
                        ),
                    ),
                ),
            ),
            e.let("ka", acc(e, a(e, "xx"), a(e, "a"), tuple_name, "keys")),
            e.let("kb", acc(e, a(e, "xx"), a(e, "b"), tuple_name, "keys")),
            count_let(e, "n1"),
            count_loop(e, "n1", e.v("ka")),
            count_let(e, "n2"),
            count_loop(e, "n2", e.v("kb")),
            e.if_only(
                e.not_(e.eq(e.fld(e.v("n1"), "v"), e.fld(e.v("n2"), "v"))),
                ret_m(e, dfalse(e)),
            ),
            e.let("ha", acc(e, a(e, "xx"), a(e, "a"), tuple_name, "held")),
            e.let("hb", acc(e, a(e, "xx"), a(e, "b"), tuple_name, "held")),
            e.let("pa", part_types_of(a(e, "a"))),
            e.let("pb", part_types_of(a(e, "b"))),
            zip_lists(
                e,
                e.v("ka"),
                e.v("kb"),
                "xa",
                "xb",
                e.mb.types_constkey(),
                e.if_only(e.not_(e.eq(e.v("xa"), e.v("xb"))), ret_m(e, dfalse(e))),
                e.if_only(
                    e.not_(
                        bool_same(
                            e.call_m(e.v("ha"), "has", e.v("xa")),
                            e.call_m(e.v("hb"), "has", e.v("xb")),
                        )
                    ),
                    ret_m(e, dfalse(e)),
                ),
                e.if_only(
                    e.not_(
                        is_equal(
                            e,
                            a(e, "xx"),
                            e.call_m(e.v("pa"), "get", e.v("xa")),
                            e.call_m(e.v("pb"), "get", e.v("xb")),
                        )
                    ),
                    ret_m(e, dfalse(e)),
                ),
            ),
            e.ret(e.not_(dfalse(e))),
        ),
    )
    types_t = e.map_type(e.mb.types_constkey(), ty(e))
    fn_impl(
        e,
        x,
        "h_src_types",
        body(
            e,
            e.let("out", e.map_new(e.mb.types_constkey(), ty(e))),
            e.let("rk", lookup(e, a(e, "xx"), a(e, "ty"), asp_iface(e, "record"))),
            e.if_only(
                e.fld(e.v("rk"), "is_some"),
                e.seq(
                    e.foreach(
                        bim0(
                            e,
                            asp_iface(e, "record"),
                            "field_types",
                            e.fld(e.v("rk"), "value"),
                        ),
                        "en",
                        e.call_m(
                            e.v("out"),
                            "put",
                            e.tup(
                                e.fld(e.v("en"), "key"),
                                e.fld(e.v("en"), "value"),
                            ),
                        ),
                    ),
                    ret_m(e, e.opt_some(types_t, e.v("out"))),
                ),
            ),
            e.ret(e.opt_none(types_t)),
        ),
    )
    fn_impl(
        e,
        x,
        "h_can_cast_parts",
        body(
            e,
            e.let("own", part_types_of(a(e, "ty"))),
            count_let(e, "n1"),
            count_loop(e, "n1", e.v("own")),
            count_let(e, "n2"),
            count_loop(e, "n2", a(e, "src")),
            e.if_only(
                e.not_(e.eq(e.fld(e.v("n1"), "v"), e.fld(e.v("n2"), "v"))),
                ret_m(e, dfalse(e)),
            ),
            e.foreach(
                e.v("own"),
                "en",
                e.seq(
                    e.if_only(
                        e.not_(e.call_m(a(e, "src"), "has", e.fld(e.v("en"), "key"))),
                        ret_m(e, dfalse(e)),
                    ),
                    e.if_only(
                        e.not_(
                            type_can_convert(
                                e,
                                a(e, "xx"),
                                a(e, "loc"),
                                e.call_m(a(e, "src"), "get", e.fld(e.v("en"), "key")),
                                e.fld(e.v("en"), "value"),
                            )
                        ),
                        ret_m(e, dfalse(e)),
                    ),
                ),
            ),
            e.ret(e.not_(dfalse(e))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_src_parts",
        body(
            e,
            e.let("out", e.map_new(e.mb.types_constkey(), er_cve_t(e))),
            e.let("st", cve_type(e, a(e, "cv"))),
            e.let("rk", lookup(e, a(e, "xx"), e.v("st"), asp_iface(e, "record"))),
            e.if_only(
                e.fld(e.v("rk"), "is_some"),
                e.seq(
                    e.foreach(
                        bim(
                            e,
                            asp_iface(e, "record"),
                            "take_fields",
                            e.fld(e.v("rk"), "value"),
                            e.rec(
                                e.p("xx", a(e, "xx")),
                                e.p("loc", a(e, "loc")),
                                e.p("value", cve_value(e, a(e, "cv"))),
                            ),
                        ),
                        "en",
                        e.call_m(
                            e.v("out"),
                            "put",
                            e.tup(
                                e.fld(e.v("en"), "key"),
                                e.fld(e.v("en"), "value"),
                            ),
                        ),
                    ),
                    ret_m(e, e.v("out")),
                ),
            ),
            e.mb.panic(e.s(target + ": not a record")),
        ),
    )
    return part_types_of


def elem_view(e, x):
    """The element view type `eview{under}` (elem-view.atz, whose docs give its behaviour) over a composite type `under`
    whose components drop. The module binds `values` and the value aspects first."""
    def_iface(e, x, "eview_m", p("under", ty(e)))
    def_obj(e, x, "eview", "element view", e.rec(p("under", ty(e))))
    # `match` on a view: the under type's union aspect (`inner`) over the place as the under type; the extracted
    # payload (a component place of the element) is the payload type's in-place use.
    def_obj(e, x, "eunion", "element view union", e.rec(p("inner", asp_iface(e, "union")), p("under", ty(e))))
    x.append(e.impl_interface(e.v("eview"), t(e, "eview_m"), p("under", in_(e, "under"))))

    def place(cv):
        """The viewed element's place, as the composite type (with the code of `cv`)."""
        return retag_values(e, cv, in_(e, "under"))

    # The view's place is the element's: a reference to it (the compiler's reference aspect) is the under's of the
    # place, and the under's reference type, read and materialization are the view's. A write through it is the
    # view's own assignment (`set` below: the element taken out and dropped, the new one put in) over the place the
    # under reads at the reference: never the under's bare store.
    ref_i = e.mb.eval_aspect_reference()
    code_t = e.mb.types_code()

    def under_ref(method, *fields):
        return bim(e, ref_i, method, lookup_v(e, xx(e), in_(e, "under"), ref_i), e.rec(p("xx", xx(e)), *fields))

    def write_leave(r):
        return e.ret(
            e.match_er(r, "__wr", e.eresult_ok(code_t, cve_code(e, e.v("__wr"))), e.eresult_errs(code_t, e.v("__wr")))
        )

    x.append(
        e.impl_interface(
            e.v("eview"),
            ref_i,
            p("ref_type", under_ref("ref_type", p("kind", a(e, "kind")))),
            p("is_place", under_ref("is_place", p("cv", place(a(e, "cv"))))),
            p("make", under_ref("make", p("loc", loc(e)), p("cv", place(a(e, "cv"))), p("kind", a(e, "kind")))),
            p("read", under_ref("read", p("loc", loc(e)), p("cv", a(e, "cv")))),
            p(
                "write",
                body(
                    e,
                    e.let("__wp", unwrap_m(e, under_ref("read", p("loc", loc(e)), p("cv", a(e, "cv"))), code_t)),
                    *replace_in_place(e, place(e.v("__wp")), a(e, "value"), leave=write_leave, ret_inner=code_t),
                ),
            ),
            p(
                "materialize",
                under_ref("materialize", p("loc", loc(e)), p("cv", a(e, "cv")), p("kind", a(e, "kind"))),
            ),
        )
    )

    self_type(
        e,
        x,
        "eview",
        e.cat(e.s("element "), ty_desc(e, in_(e, "under"))),
        e.mb.if_of(
            [
                *[
                    (e.eq(a(e, "key"), k), e.opt_some(e.mb.types_aspect(), outer(e)))
                    for k in [asp_id(e, "field"), asp_id(e, "set"), asp_id(e, "bind"), lv(e, "eview_m_id")]
                ],
                (
                    and_b(
                        e,
                        e.eq(a(e, "key"), asp_id(e, "reference")),
                        has_b(e, xx(e), in_(e, "under"), ref_i),
                    ),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    and_b(
                        e,
                        e.eq(a(e, "key"), asp_id(e, "union")),
                        has_b(e, xx(e), in_(e, "under"), asp_iface(e, "union")),
                    ),
                    e.opt_some(
                        e.mb.types_aspect(),
                        mk(
                            e,
                            "eunion",
                            p("inner", lookup_v(e, xx(e), in_(e, "under"), asp_iface(e, "union"))),
                            p("under", in_(e, "under")),
                        ),
                    ),
                ),
            ],
            e.opt_none(e.mb.types_aspect()),
        ),
        no_cast_from(e),
        cast_from_panic(e),
        is_equal(e, xx(e), outer(e), a(e, "dest_type")),
        body(e, e.ret(ok_cve(e, a(e, "cv")))),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "eview_m"),
                    is_equal(e, xx(e), in_(e, "under"), acc(e, xx(e), a(e, "other"), "eview_m", "under")),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("eview"),
            asp_iface(e, "field"),
            p(
                "field",
                body(
                    e,
                    e.let("pl", place(a(e, "value"))),
                    e.let(
                        "fp",
                        unwrap_cve_m(
                            e,
                            bim(
                                e,
                                asp_iface(e, "field"),
                                "field",
                                e.fld(lookup(e, xx(e), in_(e, "under"), asp_iface(e, "field")), "value"),
                                e.rec(p("xx", xx(e)), p("loc", loc(e)), p("value", e.v("pl")), p("key", a(e, "key"))),
                            ),
                        ),
                    ),
                    e.ret(_values_op(e, "elem_use_fn", p("cv", e.v("fp")))),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("eview"),
            e.mb.eval_aspect_set(),
            p(
                "set",
                body(e, *replace_in_place(e, place(a(e, "target")), a(e, "value"))),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("eunion"),
            asp_iface(e, "union"),
            p("variants", bim0(e, asp_iface(e, "union"), "variants", in_(e, "inner"))),
            p(
                "test",
                bim(
                    e,
                    asp_iface(e, "union"),
                    "test",
                    in_(e, "inner"),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p("base", place(a(e, "base"))),
                        p("variant_index", a(e, "variant_index")),
                    ),
                ),
            ),
            p(
                "extract",
                body(
                    e,
                    e.let(
                        "r",
                        unwrap_cve_m(
                            e,
                            bim(
                                e,
                                asp_iface(e, "union"),
                                "extract",
                                in_(e, "inner"),
                                e.rec(
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p("base", place(a(e, "base"))),
                                    p("variant_index", a(e, "variant_index")),
                                ),
                            ),
                        ),
                    ),
                    e.ret(_values_op(e, "elem_use_fn", p("cv", e.v("r")))),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("eview"),
            e.mb.eval_aspect_bind(),
            p(
                "bind",
                e.eresult_err(
                    e.mb.types_bind_result(),
                    loc(e),
                    e.cat(
                        e.s("an element "),
                        ty_desc(e, in_(e, "under")),
                        e.s(
                            " is used where its container holds it and cannot be bound: bind a field, or move it out"
                            " through the container"
                        ),
                    ),
                ),
            ),
        )
    )


def _values_op(e, name, *fields):
    """values.atz's host function `name` (an element operation) on `fields`, with the method's `xx` and `loc`."""
    return e.call(e.lower(e.fld(e.v("values"), name)), e.rec(p("xx", xx(e)), p("loc", loc(e)), *fields))


def replace_in_place(e, target, value, leave=None, ret_inner=None):
    """The statements of a `set` aspect (yielding an eresult of cve; the module binds `values`) assigning `value` to
    `target`, the place of a value of a type that drops which holds one (an element in its container's storage, the
    place a mutable borrow points at): as Rust's `*p = v`, the target's code, the new value's, the old value taken out
    of the place (values.atz's `elem_take_fn`) and dropped, the new one put in (`elem_put_fn`, which moves it).
    `leave(value)` leaves the method with the result (a return by default; `ret_m` inside a statement); the method
    returns an eresult of `ret_inner` (cve by default), which its errors leave it as."""
    leave = leave or e.ret
    ret_inner = ret_inner or e.mb.types_cve()
    return [
        e.let("__rpl", target),
        e.let("__rpb", cv_of(e, code_none(e, loc(e)), cve_value(e, e.v("__rpl")))),
        e.let("__rpo", unwrap_m(e, _values_op(e, "elem_take_fn", p("cv", e.v("__rpb"))), ret_inner)),
        e.let(
            "__rpd",
            unwrap_m(
                e,
                e.call(e.mb.eval_drop_value(), e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v("__rpo")))),
                ret_inner,
            ),
        ),
        e.let(
            "__rpp",
            unwrap_m(
                e,
                _values_op(
                    e,
                    "elem_put_fn",
                    p("place", e.v("__rpb")),
                    p("cv", cv_of(e, code_none(e, loc(e)), cve_value(e, value))),
                ),
                ret_inner,
            ),
        ),
        leave(
            ok_cve(
                e,
                cv_no(
                    e,
                    unwrap_m(
                        e,
                        code_seq(
                            e,
                            cve_code(e, e.v("__rpl")),
                            cve_code(e, value),
                            cve_code(e, e.v("__rpo")),
                            e.v("__rpd"),
                            cve_code(e, e.v("__rpp")),
                        ),
                        ret_inner,
                    ),
                ),
            )
        ),
    ]


def raw_place_refused(e, typ):
    """eresult(cve): the refusal of a plain assignment to a raw place (memory reached through a pointer: a pointer's
    element, a field of one, a global) of the type `typ`, whose values drop: nothing tracks whether the place holds a
    value, so the assignment can neither drop the old one nor know there is none; values.atz's `elem_take` (the old
    value out, the caller's to drop) and `elem_put` (the new one into a place holding none) are the operations."""
    return err_cve(
        e,
        loc(e),
        e.cat(
            e.s("a value of "),
            ty_desc(e, typ),
            e.s(
                " (which drops) cannot be assigned to a raw place: take the old value out with values.elem_take"
                " and put the new one in with values.elem_put"
            ),
        ),
    )


def composite_store_whole(e, xmod):
    """The end of a composite type's `set` when the target is not a composite binding's use: the value is stored
    whole (the target's `h_set`, `xmod` its module). When a component drops, the target is a raw place (a dropping
    composite binds part by part; an element in its container's storage is its view and a mutable borrow's place is
    replaced through the borrow, `replace_in_place`): the assignment is refused (`raw_place_refused`)."""
    return [
        e.if_only(any_elem_drops(e), ret_m(e, raw_place_refused(e, outer(e)))),
        e.ret(h_set_whole(e, xmod)),
    ]


def composite_elem(e, x, obj):
    """values.atz's element aspect of the composite type `obj` (answered when a component drops): used in its
    container's storage, the element is its view (elem-view.atz, imported as `elem_view`); put, each part goes into
    its component's place (the record aspect's `take_fields` on the place: the component places in place) through
    the part type's own `put` (assigning would drop what the storage holds); taken, the place is read as the
    composite value (its components the caller's to drop)."""
    x.append(
        e.impl_interface(
            e.v(obj),
            e.v("elem_i"),
            p(
                "use",
                body(
                    e,
                    e.ret(
                        ok_cve(
                            e,
                            retag_values(e, a(e, "cv"), e.call(e.lower(e.fld(e.v("elem_view"), "of")), outer(e))),
                        )
                    ),
                ),
            ),
            p(
                "put",
                body(
                    e,
                    # The value's code, then each part put into its component's place through the part type's own
                    # element aspect (an assignment would drop what the empty storage holds); a part held in the
                    # type has no place.
                    # the value as the composite (a conversion: a binding's use moves), its parts
                    e.let("pcv", unwrap_cve_m(e, cast_value(e, xx(e), loc(e), outer(e), a(e, "cv")))),
                    e.let(
                        "pfs",
                        bim(
                            e,
                            asp_iface(e, "record"),
                            "take_fields",
                            e.fld(lookup(e, xx(e), outer(e), asp_iface(e, "record")), "value"),
                            e.rec(p("xx", xx(e)), p("loc", loc(e)), p("value", cve_value(e, e.v("pcv")))),
                        ),
                    ),
                    # the place's code once (the component places are reached from it without it); the component
                    # places through the record aspect (in place, nothing dropped: the field aspect treats a
                    # composite it reads as a temporary whose other components drop)
                    e.let("pcodes", e.list_new(code_t(e), cve_code(e, a(e, "place")), cve_code(e, e.v("pcv")))),
                    e.let("pbare", cv_of(e, code_none(e, loc(e)), cve_value(e, a(e, "place")))),
                    e.let(
                        "ppls",
                        bim(
                            e,
                            asp_iface(e, "record"),
                            "take_fields",
                            e.fld(lookup(e, xx(e), outer(e), asp_iface(e, "record")), "value"),
                            e.rec(p("xx", xx(e)), p("loc", loc(e)), p("value", cve_value(e, e.v("pbare")))),
                        ),
                    ),
                    e.foreach(
                        e.v("pfs"),
                        "pen",
                        e.seq(
                            e.let("ppart", unwrap_cve_m(e, e.fld(e.v("pen"), "value"))),
                            e.let("pplace", unwrap_cve_m(e, e.call_m(e.v("ppls"), "get", e.fld(e.v("pen"), "key")))),
                            e.if_only(
                                e.call(
                                    e.lower(e.fld(e.v("values"), "is_runtime_value")),
                                    e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v("pplace"))),
                                ),
                                e.seq(
                                    e.let(
                                        "pput",
                                        unwrap_cve_m(
                                            e,
                                            e.call(
                                                e.lower(e.fld(e.v("values"), "elem_put_fn")),
                                                e.rec(
                                                    p("xx", xx(e)),
                                                    p("loc", loc(e)),
                                                    p("place", e.v("pplace")),
                                                    p("cv", e.v("ppart")),
                                                ),
                                            ),
                                        ),
                                    ),
                                    e.push(e.v("pcodes"), cve_code(e, e.v("pput"))),
                                ),
                            ),
                        ),
                    ),
                    e.ret(
                        ok_cve(
                            e,
                            cv_no(
                                e,
                                unwrap_m(
                                    e,
                                    bim(
                                        e,
                                        e.mb.eval_target(),
                                        "seq",
                                        e.fld(xx(e), "target"),
                                        e.rec(p("loc", loc(e)), p("entries", e.v("pcodes"))),
                                    ),
                                    e.mb.types_cve(),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            p("take", body(e, e.ret(ok_cve(e, a(e, "cv"))))),
        )
    )


def composite_binding(e, x, b, comps_of, place_t=None):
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
    bt = e.mb.eval_binding()
    st = e.mb.builtin("eval", "binding_setter")
    parts_t = e.list_type(bt)
    place_fields = [] if place_t is None else [p("place", place_t)]
    def_obj(e, x, binding, "composite binding", e.rec(p("ty", ty(e)), p("parts", parts_t), *place_fields))
    if place_t is not None:
        accessor(e, x, binding, "place", place_t)

    def kept_place(of):
        """The place field of the binding `of` (a binding object expression) carried into a rebuilt one."""
        return [] if place_t is None else [p("place", e.call_m(of, "place", e.tup()))]

    def use_of(uses):
        if place_t is None:
            return comps_of(in_(e, "ty"), uses)
        return comps_of(in_(e, "ty"), uses, in_(e, "place"))

    def_obj(
        e,
        x,
        setter,
        "composite part setter",
        e.rec(p("setter", st), p("ty", ty(e)), p("index", int_t(e))),
    )
    accessor(e, x, binding, "parts", parts_t)
    x.append(e.impl_interface(e.v(binding), e.fld(e.v("values"), "binding_parts"), p("binding_parts", in_(e, "parts"))))

    def rec_xl(*fields):
        return e.rec(p("xx", xx(e)), p("loc", loc(e)), *fields)

    x.append(
        e.impl_interface(
            e.v(binding),
            bt,
            p(
                "use",
                body(
                    e,
                    e.let("uses", e.list_new(cve_t(e))),
                    count_let(e, "ui"),
                    e.foreach(
                        in_(e, "parts"),
                        "pb",
                        e.seq(
                            e.push(
                                e.v("uses"),
                                unwrap_m(
                                    e,
                                    bim(
                                        e,
                                        bt,
                                        "use",
                                        e.v("pb"),
                                        rec_xl(
                                            p(
                                                "setter",
                                                mk(
                                                    e,
                                                    setter,
                                                    p("setter", a(e, "setter")),
                                                    p("ty", in_(e, "ty")),
                                                    p("index", e.fld(e.v("ui"), "v")),
                                                ),
                                            ),
                                            p("code", code_none(e, loc(e))),
                                        ),
                                    ),
                                    cve_t(e),
                                ),
                            ),
                            e.incr(e.fld(e.v("ui"), "v")),
                        ),
                    ),
                    e.ret(e.eresult_ok(cve_t(e), cv_of(e, a(e, "code"), use_of(e.v("uses"))))),
                ),
            ),
            p(
                "drop",
                body(
                    e,
                    e.let("codes", e.list_new(code_t(e))),
                    e.foreach(
                        in_(e, "parts"),
                        "pb",
                        e.push(e.v("codes"), unwrap_m(e, bim(e, bt, "drop", e.v("pb"), rec_xl()), code_t(e))),
                    ),
                    *reversed_codes(e, e.v("codes")),
                    e.ret(
                        bim(
                            e,
                            e.mb.eval_target(),
                            "seq",
                            e.fld(xx(e), "target"),
                            e.rec(p("loc", loc(e)), p("entries", e.v("rcodes"))),
                        )
                    ),
                ),
            ),
            p(
                "fork",
                e.seq(
                    e.let("forked", e.list_new(bt)),
                    e.foreach(in_(e, "parts"), "pb", e.push(e.v("forked"), bim0(e, bt, "fork", e.v("pb")))),
                    e.ret(mk(e, binding, p("ty", in_(e, "ty")), p("parts", e.v("forked")), *kept_place(outer(e)))),
                ),
            ),
            p(
                "merge",
                body(
                    e,
                    e.let("merged", e.list_new(bt)),
                    count_let(e, "mi"),
                    e.foreach(
                        in_(e, "parts"),
                        "pb",
                        e.seq(
                            e.let("os", e.list_new(bt)),
                            e.foreach(
                                a(e, "others"),
                                "o",
                                e.push(
                                    e.v("os"),
                                    e.call_m(
                                        e.call_m(reinterpret(e, e.v("o"), binding), "parts", e.tup()),
                                        "get",
                                        e.fld(e.v("mi"), "v"),
                                    ),
                                ),
                            ),
                            e.push(
                                e.v("merged"),
                                unwrap_m(e, bim(e, bt, "merge", e.v("pb"), rec_xl(p("others", e.v("os")))), bt),
                            ),
                            e.incr(e.fld(e.v("mi"), "v")),
                        ),
                    ),
                    e.ret(
                        e.eresult_ok(
                            bt, mk(e, binding, p("ty", in_(e, "ty")), p("parts", e.v("merged")), *kept_place(outer(e)))
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v(setter),
            st,
            p(
                "get",
                e.match_of(
                    setter_get(e, in_(e, "setter")),
                    "__g",
                    None,
                    p("none", e.opt_none(bt)),
                    p(
                        "some",
                        e.opt_some(
                            bt,
                            e.call_m(
                                e.call_m(reinterpret(e, e.v("__g"), binding), "parts", e.tup()), "get", in_(e, "index")
                            ),
                        ),
                    ),
                ),
            ),
            p(
                "set",
                e.match_of(
                    setter_get(e, in_(e, "setter")),
                    "__g",
                    None,
                    p("none", e.mb.as_(e.b(False), bool_t(e))),
                    p(
                        "some",
                        e.mb.labeled(
                            "cs",
                            e.seq(
                                e.let("replaced", e.list_new(bt)),
                                count_let(e, "si"),
                                e.foreach(
                                    e.call_m(reinterpret(e, e.v("__g"), binding), "parts", e.tup()),
                                    "pb",
                                    e.seq(
                                        e.push(
                                            e.v("replaced"),
                                            e.if_else(
                                                e.eq(e.fld(e.v("si"), "v"), in_(e, "index")),
                                                a(e, "new_binding"),
                                                e.v("pb"),
                                            ),
                                        ),
                                        e.incr(e.fld(e.v("si"), "v")),
                                    ),
                                ),
                                e.mb.return_to(
                                    "cs",
                                    bim(
                                        e,
                                        st,
                                        "set",
                                        in_(e, "setter"),
                                        rec_xl(
                                            p(
                                                "new_binding",
                                                mk(
                                                    e,
                                                    binding,
                                                    p("ty", in_(e, "ty")),
                                                    p("parts", e.v("replaced")),
                                                    *kept_place(reinterpret(e, e.v("__g"), binding)),
                                                ),
                                            ),
                                            p("drop_modified", a(e, "drop_modified")),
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


def composite_part_bind(e, br_t, qcs, elems):
    """Statements in a composite's bind binding `pbinds` to a binding of every component code value of `qcs` (in
    order, each of the type at the same position of `elems`) through its type's bind aspect, and `pcodes` to their
    bind codes; a component type without one is the error (`br_t` the method's result type)."""
    return [
        e.let("pbinds", e.list_new(e.mb.eval_binding())),
        e.let("pcodes", e.list_new(code_t(e))),
        count_let(e, "pbi"),
        e.foreach(
            qcs,
            "pq",
            e.seq(
                e.let("pet", e.call_m(elems, "get", e.fld(e.v("pbi"), "v"))),
                e.let("pub", lookup(e, xx(e), e.v("pet"), e.mb.eval_aspect_bind())),
                e.if_only(
                    e.not_(e.fld(e.v("pub"), "is_some")),
                    ret_m(
                        e,
                        e.eresult_err(
                            br_t,
                            loc(e),
                            e.cat(e.s("composite component "), ty_desc(e, e.v("pet")), e.s(" cannot be bound")),
                        ),
                    ),
                ),
                e.let(
                    "pr",
                    unwrap_m(
                        e,
                        bim(
                            e,
                            e.mb.eval_aspect_bind(),
                            "bind",
                            e.fld(e.v("pub"), "value"),
                            e.rec(
                                p("xx", xx(e)),
                                p("loc", loc(e)),
                                p("cv", unwrap_m(e, cast_value(e, xx(e), loc(e), e.v("pet"), e.v("pq")), br_t)),
                            ),
                        ),
                        br_t,
                    ),
                ),
                e.push(e.v("pbinds"), e.fld(e.v("pr"), "binding")),
                e.push(e.v("pcodes"), e.fld(e.v("pr"), "code")),
                e.incr(e.fld(e.v("pbi"), "v")),
            ),
        ),
    ]


def comps_drop(e, val, parts_of):
    """Statements opening a composite's drop: when the composite value `val` (the target's value object) is made of
    component code values (`parts_of(comps)`, `comps` the source's payload), they drop last first after the value's
    own code, and the method returns."""
    return [
        e.match_of(
            e.call_m(val, "source", e.tup()),
            "__ds",
            e.seq(),
            p(
                "comps",
                e.seq(
                    e.let("dcs", e.list_new(code_t(e))),
                    e.foreach(
                        parts_of(e.v("__ds")),
                        "dpc",
                        e.push(
                            e.v("dcs"),
                            unwrap_m(
                                e,
                                e.call(
                                    e.mb.eval_drop_value(),
                                    e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v("dpc"))),
                                ),
                                code_t(e),
                            ),
                        ),
                    ),
                    *reversed_codes(e, e.v("dcs")),
                    e.let("dall", e.list_new(code_t(e), cve_code(e, a(e, "cv")))),
                    e.foreach(e.v("rcodes"), "drc", e.push(e.v("dall"), e.v("drc"))),
                    ret_m(
                        e,
                        e.eresult_ok(
                            code_t(e),
                            unwrap_m(
                                e,
                                bim(
                                    e,
                                    e.mb.eval_target(),
                                    "seq",
                                    e.fld(xx(e), "target"),
                                    e.rec(p("loc", loc(e)), p("entries", e.v("dall"))),
                                ),
                                code_t(e),
                            ),
                        ),
                    ),
                ),
            ),
        )
    ]


def view_body(e, is_target, val_of, val_ty, comps_of, parts_of):
    """The body of a register target's `h_view{xx, loc, cv}` (values.atz's `view_i` for its composites): a composite
    of component code values comes back with each component viewed through its own type's `view_i` when it has one
    (an owned part's reference reads as its owner-typed value, nothing moves) and as it is otherwise; a materialized
    value, or any other, is itself. Helpers as `settle_body`'s."""
    vi = e.lower(e.fld(e.v("values"), "view_i"))
    return body(
        e,
        e.if_only(e.not_(is_target(a(e, "cv"))), ret_m(e, a(e, "cv"))),
        e.let("vlv", val_of(a(e, "cv"))),
        e.match_of(
            e.call_m(e.v("vlv"), "source", e.tup()),
            "vs",
            e.seq(),
            p(
                "comps",
                e.seq(
                    e.let("vparts", e.list_new(cve_t(e))),
                    e.foreach(
                        parts_of(e.v("vs")),
                        "vpc",
                        e.seq(
                            e.let("vpi", lookup(e, xx(e), cve_type(e, e.v("vpc")), vi)),
                            e.push(
                                e.v("vparts"),
                                e.if_else(
                                    e.fld(e.v("vpi"), "is_some"),
                                    must_ok(
                                        e,
                                        bim(
                                            e,
                                            vi,
                                            "view",
                                            e.fld(e.v("vpi"), "value"),
                                            e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v("vpc"))),
                                        ),
                                    ),
                                    e.v("vpc"),
                                ),
                            ),
                        ),
                    ),
                    ret_m(e, cv_of(e, cve_code(e, a(e, "cv")), comps_of(val_ty(e.v("vlv")), e.v("vparts"), e.v("vs")))),
                ),
            ),
        ),
        e.ret(a(e, "cv")),
    )


def settle_body(e, is_target, val_of, val_ty, comps_of, parts_of, tuple_iface):
    """The body of a register target's `h_settle{xx, loc, cv}`: a composite of component code values (a composite
    binding's use holds its parts as they were read: an owned part's reference) comes back with each component cast to
    its component type (an owned reference moves out of its binding) and settled in turn, so it materializes from the
    target's values; any other value comes back as it is. `is_target(cv)` tells the target's values, `val_of(cv)` the
    value object, `val_ty(v)` its type, `parts_of(comps)` a composite's parts (`comps` the source's payload),
    `comps_of(ty, parts, comps)` makes the composite of new parts as `comps` was (at its place), `tuple_iface` names
    the composite types' interface (its `elems`)."""
    return body(
        e,
        e.if_only(e.not_(is_target(a(e, "cv"))), ret_m(e, a(e, "cv"))),
        e.let("slv", val_of(a(e, "cv"))),
        e.match_of(
            e.call_m(e.v("slv"), "source", e.tup()),
            "ss",
            e.seq(),
            p(
                "comps",
                e.seq(
                    e.let("selems", acc(e, xx(e), val_ty(e.v("slv")), tuple_iface, "elems")),
                    e.let("sparts", e.list_new(cve_t(e))),
                    count_let(e, "si"),
                    e.foreach(
                        parts_of(e.v("ss")),
                        "spc",
                        e.seq(
                            e.let(
                                "sc",
                                must_ok(
                                    e,
                                    cast_value(
                                        e,
                                        xx(e),
                                        loc(e),
                                        e.call_m(e.v("selems"), "get", e.fld(e.v("si"), "v")),
                                        e.v("spc"),
                                    ),
                                ),
                            ),
                            e.push(
                                e.v("sparts"),
                                hf_rec(e, "h_settle", p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v("sc"))),
                            ),
                            e.incr(e.fld(e.v("si"), "v")),
                        ),
                    ),
                    ret_m(e, cv_of(e, cve_code(e, a(e, "cv")), comps_of(val_ty(e.v("slv")), e.v("sparts"), e.v("ss")))),
                ),
            ),
        ),
        e.ret(a(e, "cv")),
    )


# The flattening host functions a shared-slot layout uses (`flat_impls`), exported under these names.
FLAT_EXPORTS = ["flat_slots", "flat_split", "flat_join"]

# What `flat_defs`/`flat_impls` need of a target: its `fn_def(e, out, name, arg_type, ret)`, its value object
# (`val`, e.g. "wval"), instruction object (`inst`) and tuple aspect (`tuple`); `comps(e, st, val)`, statements binding
# `qcs` to the components (code values) of the composite value `val` of type `st`; `part_t(e)`, `part_of(e, v)` and
# `whole(e, ty, parts)`: the type of a built composite's component, one from the built value `v`, and the composite
# value of `ty` over them; `leaf(e, cv)`, the leaf code value `cv` as a value its view as another type (a slot type or
# back) reads the same: a value in a place whose read takes its width from the value's type is read out first (its
# code after `cv`'s), a target whose leaf and slot types share their representation yields `cv`; `scalars`, the slot
# types a leaf travels as by its target type's ir name ((name, make(e)) pairs); `ir_named(e, ty)`, whether the type
# `ty` has an ir name, and `ir_of(e, ty)`, that name.
FlatTarget = namedtuple(
    "FlatTarget",
    ["fn_def", "val", "inst", "tuple", "comps", "part_t", "part_of", "whole", "leaf", "scalars", "ir_named", "ir_of"],
)


def _flat_retyped(e, ft, value, type_):
    """The target value `value` viewed as `type_` (what its `retag` yields)."""
    return mk(e, ft.val, p("ty", type_), p("source", e.call_m(value, "source", e.tup())))


def _flat_val_of(e, ft, cve_tp):
    return reinterpret(e, cve_value(e, cve_tp), ft.val)


def _flat_code_of(e, insts):
    return hf(e, "h_code", insts)


def flat_defs(e, x, ft):
    """The flattening host functions (`flat_impls`)."""
    ft.fn_def(e, x, "h_flat_slot", e.rec(p("xx", xx_t(e)), p("ty", ty(e))), ty(e))
    ft.fn_def(e, x, "h_flat_slots", e.rec(p("xx", xx_t(e)), p("ty", ty(e))), e.list_type(ty(e)))
    ft.fn_def(
        e,
        x,
        "h_flat_split",
        e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("cv", cve_t(e))),
        e.rec(p("code", code_t(e)), p("leaves", e.list_type(cve_t(e)))),
    )
    ft.fn_def(
        e,
        x,
        "h_flat_build",
        e.rec(
            p("xx", xx_t(e)),
            p("loc", loc_t(e)),
            p("ty", ty(e)),
            p("vals", e.list_type(t(e, ft.val))),
            p("at", int_t(e)),
        ),
        e.rec(p("v", t(e, ft.val)), p("at", int_t(e))),
    )
    ft.fn_def(
        e,
        x,
        "h_flat_join",
        e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("ty", ty(e)), p("leaves", e.list_type(cve_t(e)))),
        cve_t(e),
    )


def flat_impls(e, x, ft):
    """A value flattened to its scalar leaves, for a shared-slot layout (collections/union.py): `flat_slot{xx, ty}` is
    the slot type of the leaf type `ty` (the scalar `ft.scalars` names for its ir name, a type with no ir name or none
    of theirs as itself); `flat_slots{xx, ty}` that of each of `ty`'s leaves in order (the components of a composite,
    nested); `flat_split{xx, loc, cv}` is `{code, leaves}`, the leaves of the value `cv` (each
    read out of its place, `ft.leaf`, and viewed as its slot type) and the code of `cv`, of its literal parts and of
    their extraction, in order; `flat_join{xx, loc, ty, leaves}` is the value of `ty` over leaves of its slot types
    (each viewed as its leaf type where it is), with the leaves' code in order (`h_flat_build` builds it, consuming
    the leaves from `at`). Splitting materializes a leaf before its view as the slot type: a place read through a
    wider view would take the view's width. Joining views the slot in place: the slot holds the leaf's bits at its
    start (a store of the widened leaf), so a narrower view reads them, and a payload read out of its slots keeps its
    places (assignable through a mutable borrow of the union)."""
    fn_impl(
        e,
        x,
        "h_flat_slot",
        body(
            e,
            e.if_only(e.not_(ft.ir_named(e, a(e, "ty"))), ret_m(e, a(e, "ty"))),
            e.let("ir", ft.ir_of(e, a(e, "ty"))),
            e.ret(
                e.mb.if_of(
                    [(e.eq(e.v("ir"), e.s(name)), e.mb.as_(make(e), ty(e))) for name, make in ft.scalars], a(e, "ty")
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_flat_slots",
        body(
            e,
            e.let("fs", e.list_new(ty(e))),
            e.if_only(
                has(e, xx(e), a(e, "ty"), ft.tuple),
                e.seq(
                    e.foreach(
                        acc(e, xx(e), a(e, "ty"), ft.tuple, "elems"),
                        "fe",
                        e.foreach(
                            hf_rec(e, "h_flat_slots", p("xx", xx(e)), p("ty", e.v("fe"))),
                            "ft",
                            push(e, e.v("fs"), e.v("ft")),
                        ),
                    ),
                    ret_m(e, e.v("fs")),
                ),
            ),
            push(e, e.v("fs"), hf_rec(e, "h_flat_slot", p("xx", xx(e)), p("ty", a(e, "ty")))),
            e.ret(e.v("fs")),
        ),
    )
    fn_impl(
        e,
        x,
        "h_flat_split",
        body(
            e,
            e.let("fo", e.list_new(lt(e, ft.inst))),
            append_code(e, e.v("fo"), cve_code(e, a(e, "cv"))),
            e.let("lv", e.list_new(cve_t(e))),
            e.let("st", cve_type(e, a(e, "cv"))),
            e.if_only(
                has(e, xx(e), e.v("st"), ft.tuple),
                e.seq(
                    *ft.comps(e, e.v("st"), _flat_val_of(e, ft, a(e, "cv"))),
                    e.foreach(
                        e.v("qcs"),
                        "pc",
                        e.seq(
                            e.let(
                                "r",
                                hf_rec(e, "h_flat_split", p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v("pc"))),
                            ),
                            append_code(e, e.v("fo"), e.fld(e.v("r"), "code")),
                            e.foreach(e.fld(e.v("r"), "leaves"), "rl", push(e, e.v("lv"), e.v("rl"))),
                        ),
                    ),
                    ret_m(e, e.rec(p("code", _flat_code_of(e, e.v("fo"))), p("leaves", e.v("lv")))),
                ),
            ),
            # `cv`'s code is in `fo` already: the leaf is read out of a place from its bare value
            e.let("fl", ft.leaf(e, cv_of(e, code_none(e, loc(e)), _flat_val_of(e, ft, a(e, "cv"))))),
            append_code(e, e.v("fo"), cve_code(e, e.v("fl"))),
            push(
                e,
                e.v("lv"),
                cv_of(
                    e,
                    code_none(e, loc(e)),
                    _flat_retyped(
                        e,
                        ft,
                        _flat_val_of(e, ft, e.v("fl")),
                        hf_rec(e, "h_flat_slot", p("xx", xx(e)), p("ty", e.v("st"))),
                    ),
                ),
            ),
            e.ret(e.rec(p("code", _flat_code_of(e, e.v("fo"))), p("leaves", e.v("lv")))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_flat_build",
        body(
            e,
            e.if_only(
                has(e, xx(e), a(e, "ty"), ft.tuple),
                e.seq(
                    # a composite with no leaves (a zero-field struct) is its zero: a composite of no parts has no value
                    e.if_only(
                        e.eq(e.fld(acc(e, xx(e), a(e, "ty"), ft.tuple, "elems"), "len"), e.int_of(0)),
                        e.seq(
                            e.let("zi", e.lower(e.fld(e.v("values"), "zero_i"))),
                            ret_m(
                                e,
                                e.rec(
                                    p(
                                        "v",
                                        _flat_val_of(
                                            e,
                                            ft,
                                            e.match_er(
                                                bim(
                                                    e,
                                                    e.v("zi"),
                                                    "zero",
                                                    e.fld(lookup(e, xx(e), a(e, "ty"), e.v("zi")), "value"),
                                                    e.rec(p("xx", xx(e)), p("loc", loc(e))),
                                                ),
                                                "__z",
                                                e.v("__z"),
                                                e.mb.panic(e.s("flat: the zero of a composite without leaves failed")),
                                            ),
                                        ),
                                    ),
                                    p("at", a(e, "at")),
                                ),
                            ),
                        ),
                    ),
                    e.let("bparts", e.list_new(ft.part_t(e))),
                    e.let("bat", e.rec(p("v", a(e, "at")))),
                    e.foreach(
                        acc(e, xx(e), a(e, "ty"), ft.tuple, "elems"),
                        "be",
                        e.seq(
                            e.let(
                                "br",
                                hf_rec(
                                    e,
                                    "h_flat_build",
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p("ty", e.v("be")),
                                    p("vals", a(e, "vals")),
                                    p("at", e.fld(e.v("bat"), "v")),
                                ),
                            ),
                            push(e, e.v("bparts"), ft.part_of(e, e.fld(e.v("br"), "v"))),
                            e.mb.set(e.fld(e.v("bat"), "v"), e.fld(e.v("br"), "at")),
                        ),
                    ),
                    ret_m(
                        e,
                        e.rec(p("v", ft.whole(e, a(e, "ty"), e.v("bparts"))), p("at", e.fld(e.v("bat"), "v"))),
                    ),
                ),
            ),
            e.ret(
                e.rec(
                    p("v", _flat_retyped(e, ft, e.call_m(a(e, "vals"), "get", a(e, "at")), a(e, "ty"))),
                    p("at", e.mb.operator_add(a(e, "at"), e.int_of(1))),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_flat_join",
        body(
            e,
            e.let("jo", e.list_new(lt(e, ft.inst))),
            e.let("jv", e.list_new(lt(e, ft.val))),
            e.foreach(
                a(e, "leaves"),
                "jl",
                e.seq(
                    append_code(e, e.v("jo"), cve_code(e, e.v("jl"))),
                    push(e, e.v("jv"), _flat_val_of(e, ft, e.v("jl"))),
                ),
            ),
            e.let(
                "jr",
                hf_rec(
                    e,
                    "h_flat_build",
                    p("xx", xx(e)),
                    p("loc", loc(e)),
                    p("ty", a(e, "ty")),
                    p("vals", e.v("jv")),
                    p("at", e.int_of(0)),
                ),
            ),
            e.ret(cv_of(e, _flat_code_of(e, e.v("jo")), e.fld(e.v("jr"), "v"))),
        ),
    )
