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

from ..eco_mb import p
from ..memory.destructor import (
    refuse_borrow_part,
    floor_none,
    levels_dispatch,
    levels_impl,
)
from ..core import values
from ..memory import destructor, lifetimes
from ..target_mb import (
    unwrap_cve_m,
    TargetLlvm,
    bind_value_aspects,
    code_none,
    cv_of,
    drop_i,
    composite_parts,
    argument_fields,
    field,
    owner_result,
    const_arg,
    lower_wrap,
    a,
    acc,
    conv,
    accessor,
    and_b,
    asp_id,
    asp_iface,
    bim,
    bim0,
    body,
    bool_t,
    call_result,
    no_cast_from,
    cast_from_panic,
    cast_to_panic,
    cast_value,
    code_t,
    const_fn,
    const_type_arg,
    cv_no,
    cve_code,
    cve_t,
    cve_type,
    cve_value,
    const_eval_in,
    def_iface,
    def_obj,
    err_cve,
    fail_ret,
    fn_type_of,
    ident_of,
    ty_desc,
    graft,
    handle_type,
    has,
    has_b,
    in_,
    is_equal,
    key_str,
    ptr_at,
    loc,
    lookup,
    lookup_v,
    lt,
    mk,
    no_cast_to,
    ok_cve,
    ret_m,
    retag_values,
    self_type,
    staged_in,
    t,
    ty,
    unwrap_m,
    unwrap_or,
    up,
    xx,
)
from .vec import size_of

FILE = "record-llvm.atz"

# Stage depths: a dependency body made in a const function's host body, or a `staged_in` in a module-level method
# body, is two stages below the module and one below the enclosing body's locals.
BODY_MOD = 2
BODY_HOST = 1

# The constructor kinds: `new` allocates and stores (through `store`, over the record argument), `drop` destroys the
# owned fields. A constructor carries the record handle type and the target types it allocates and frees with; the
# pointer conversion is the module's.
CTOR_TYPES = ["rt", "pv"]


def _field_access(e, c, name):
    return e.call_m(c, name, e.tup())


def _elem_fn(e, name, *fields):
    """values.atz's element operation host function `name` (`elem_use_fn`, `elem_put_fn`, `elem_take_fn`) on
    `fields`: an eresult(cve)."""
    return e.call(e.lower(e.fld(e.v("values"), name)), e.rec(p("xx", xx(e)), p("loc", loc(e)), *fields))


def place_lets(e, bind, ptr_cv, c, pst, which, fail):
    """Host statements binding `bind` to the place of the field `c` in the record at `ptr_cv` (a code value of the
    handle, a variable reference), viewed as `which` (`ty` the stored type, `ref` the read type): the struct's
    field through the pointer as its representation `pst` (`ptr(st)`), retagged to that type (the same
    representation); an error leaves by `fail` (a `Fail`).
    """
    return [
        e.let(bind + "_v", retag_values(e, ptr_cv, pst)),
        # the record the pointer points at (its element 0), then the record's field
        e.let(
            bind + "_r",
            unwrap_or(e, const_eval_in(e, xx(e), loc(e), e.stage(ptr_at(e, graft(e, e.v(bind + "_v")), e.n(0)))), fail),
        ),
        e.let(
            bind + "_p",
            unwrap_or(
                e,
                bim(
                    e,
                    asp_iface(e, "field"),
                    "field",
                    lookup_v(e, xx(e), cve_type(e, e.v(bind + "_r")), asp_iface(e, "field")),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p("value", e.v(bind + "_r")),
                        p("key", _field_access(e, c, "key")),
                    ),
                ),
                fail,
            ),
        ),
        e.let(bind, retag_values(e, e.v(bind + "_p"), _field_access(e, c, which))),
    ]


def rfield(e, x):
    """A field: its key, type (`ty`) and whether it drops (`drops`: handled through its type's element aspect); its
    offset is the struct's (`rt.st`)."""
    fields = [
        ("key", e.mb.types_constkey()),
        ("ty", ty(e)),
        ("drops", bool_t(e)),
    ]
    def_obj(e, x, "rfield", "record field", e.rec(*[p(f, ft) for f, ft in fields]))
    for f, ft in fields:
        accessor(e, x, "rfield", f, ft)


def rt(e, x, desc):
    """The record handle type `rt`: the struct's pointer `pst` whose fields are the record's field places (the
    struct `st`'s, through the handle as that pointer); two handle types are equal when their structs are.
    """
    fields = [
        p("caps", e.list_type(t(e, "rfield"))),
        p("size", e.mb.types_int()),
        p("floor", e.fld(e.v("destructor"), "floor_t")),
        p("st", ty(e)),
        p("pst", ty(e)),
    ]

    field_body = body(
        e,
        e.let(
            "cf",
            tm.member_find(e, in_(e, "caps"), lt(e, "rfield"), lambda m: _field_access(e, m, "key"), a(e, "key")),
        ),
        e.if_only(
            e.fld(e.v("cf"), "is_some"),
            e.seq(
                *place_lets(e, "__pl", a(e, "value"), e.fld(e.v("cf"), "value", "m"), in_(e, "pst"), "ty", fail_ret(e)),
                e.if_only(
                    e.not_(_field_access(e, e.fld(e.v("cf"), "value", "m"), "drops")), ret_m(e, ok_cve(e, e.v("__pl")))
                ),
                ret_m(e, _elem_fn(e, "elem_use_fn", p("cv", e.v("__pl")))),
            ),
        ),
        e.ret(err_cve(e, loc(e), e.cat(e.s(desc + " has no field "), key_str(e, a(e, "key"))))),
    )
    handle_type(
        e,
        x,
        "rt",
        "rt_m",
        desc,
        fields,
        {},
        [],
        under="pst",
        from_under=True,
        desc_expr=e.s(desc),
        identity="st",
        field=field_body,
        extra_dispatch=[levels_dispatch(e)],
    )
    levels_impl(e, x, "rt")


def codes_seq(e, codes):
    """The target's sequence of the host code values in the list `codes`; errors return an eresult(cve)."""
    return unwrap_m(
        e,
        bim(
            e,
            e.mb.eval_target(),
            "seq",
            e.fld(xx(e), "target"),
            e.rec(p("loc", loc(e)), p("entries", codes)),
        ),
        e.mb.types_cve(),
    )


def alloc(e, tg, size_expr):
    """Staged (in a module method body): the record's pointer, null for a record without storage (the module's
    `null_v`, a host declaration)."""
    return e.if_else(e.eq(size_expr, e.n(0)), tg.null(e, BODY_MOD), tg.malloc(e, size_expr, BODY_MOD))


def _staged_or(e, expr, fail):
    """The code value of `expr` staged in (`staged_in`), its errors leaving by `fail` (a `Fail`)."""
    return unwrap_or(e, const_eval_in(e, xx(e), loc(e), e.stage(expr)), fail)


def store_parts(e, label):
    """The `store` constructor's call: `(p, {name: value, ...})`, each field's value cast to its type into its place
    (a field that drops: put through its type's element aspect, moving the value: the record owns it from then
    on). The two elements, then every field, are taken before any failure leaves: the errors of all of them are the
    call's."""

    def fields_loop(part):
        # in the order of the record value's parts, which is the order its code evaluates them in (a part's value
        # may be computed by an earlier part's code)
        return e.foreach(
            e.v("fields"),
            "fen",
            part.block(
                e.let(
                    "cf",
                    tm.member_find(
                        e,
                        acc(e, xx(e), in_(e, "rt"), "rt_m", "caps"),
                        lt(e, "rfield"),
                        lambda m: _field_access(e, m, "key"),
                        e.fld(e.v("fen"), "key"),
                    ),
                ),
                e.if_only(
                    e.not_(e.fld(e.v("cf"), "is_some")),
                    part.fail(e.cat(e.s(label + ": no field "), key_str(e, e.fld(e.v("fen"), "key")))),
                ),
                e.let("c", e.fld(e.v("cf"), "value", "m")),
                e.let(
                    "vcv",
                    unwrap_or(
                        e,
                        cast_value(
                            e,
                            xx(e),
                            loc(e),
                            _field_access(e, e.v("c"), "ty"),
                            unwrap_or(e, e.fld(e.v("fen"), "value"), part.fail),
                        ),
                        part.fail,
                    ),
                ),
                *place_lets(
                    e,
                    "pl",
                    e.v("pcv"),
                    e.v("c"),
                    acc(e, xx(e), in_(e, "rt"), "rt_m", "pst"),
                    "ty",
                    part.fail,
                ),
                e.let(
                    "scv",
                    e.if_else(
                        _field_access(e, e.v("c"), "drops"),
                        unwrap_or(e, _elem_fn(e, "elem_put_fn", p("place", e.v("pl")), p("cv", e.v("vcv"))), part.fail),
                        _staged_or(e, e.mb.set(graft(e, e.v("pl")), graft(e, e.v("vcv"))), part.fail),
                    ),
                ),
                e.push(e.v("codes"), cve_code(e, e.v("scv"))),
            ),
        )

    return [
        e.let("els", composite_parts(e, a(e, "argument"), "record")),
        tm.gather_let(e, "sp_ec"),
        *[
            tm.part_opt(
                e,
                "sp_ec",
                n,
                cve_t(e),
                lambda f, i=i, n=n: [
                    e.let(n, unwrap_or(e, e.call_m(e.v("els"), "get", tm.index_key(e, e.int_of(i))), f))
                ],
            )
            for i, n in enumerate(["pcv", "rcv"])
        ],
        tm.fail_gathered(e, "sp_ec", fail_ret(e)),
        tm.part_value(e, "pcv"),
        tm.part_value(e, "rcv"),
        e.if_only(
            e.not_(has_b(e, xx(e), cve_type(e, e.v("rcv")), asp_iface(e, "record"))),
            ret_m(e, err_cve(e, loc(e), label + ": new takes a record of the fields")),
        ),
        e.let("fields", composite_parts(e, e.v("rcv"), "record")),
        e.let("codes", e.list_new(code_t(e))),
        e.push(e.v("codes"), cve_code(e, e.v("pcv"))),
        # every field is given
        *tm.parts_each(
            e,
            fail_ret(e),
            "sg",
            lambda part: e.foreach(
                acc(e, xx(e), in_(e, "rt"), "rt_m", "caps"),
                "c",
                part.block(
                    e.let(
                        "fcv",
                        unwrap_or(e, e.call_m(e.v("fields"), "get", _field_access(e, e.v("c"), "key")), part.fail),
                    )
                ),
            ),
        ),
        *tm.parts_each(e, fail_ret(e), "sf", fields_loop),
        ret_m(e, ok_cve(e, cv_no(e, codes_seq(e, e.v("codes"))))),
    ]


def _drop_fields_loop(e, part, hcv, skip):
    """The loop taking every field that drops (but the field `skip`, a constkey, when given) of the record at `hcv`
    out of its place and dropping it, its codes pushed to `codes`."""
    drops = _field_access(e, e.v("c"), "drops")
    if skip is not None:
        drops = and_b(e, drops, e.not_(e.eq(_field_access(e, e.v("c"), "key"), skip)))
    return e.foreach(
        acc(e, xx(e), in_(e, "rt"), "rt_m", "caps"),
        "c",
        part.block(
            e.if_only(
                drops,
                e.seq(
                    *place_lets(
                        e,
                        "pl",
                        hcv,
                        e.v("c"),
                        acc(e, xx(e), in_(e, "rt"), "rt_m", "pst"),
                        "ty",
                        part.fail,
                    ),
                    e.let("tcv", unwrap_or(e, _elem_fn(e, "elem_take_fn", p("cv", e.v("pl"))), part.fail)),
                    e.push(e.v("codes"), cve_code(e, e.v("tcv"))),
                    e.push(
                        e.v("codes"),
                        unwrap_or(
                            e,
                            e.call(
                                e.mb.eval_drop_value(),
                                e.rec(
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p("cv", cv_of(e, code_none(e, loc(e)), cve_value(e, e.v("tcv")))),
                                ),
                            ),
                            part.fail,
                        ),
                    ),
                ),
            ),
        ),
    )


def drop_parts(e):
    """The `drop` constructor's call: `(self)`, each field that drops taken out of its place (its type's element
    aspect) and dropped; every field is staged before any failure leaves."""
    return [
        e.let("codes", e.list_new(code_t(e))),
        e.push(e.v("codes"), cve_code(e, a(e, "argument"))),
        *tm.parts_each(e, fail_ret(e), "df", lambda part: _drop_fields_loop(e, part, a(e, "argument"), None)),
        ret_m(e, ok_cve(e, cv_no(e, codes_seq(e, e.v("codes"))))),
    ]


def _pair_parts(e, label, names):
    """Host statements binding the two code values of the call's argument, a pair, to `names`; then the second, a
    constant key, as `key` (both elements are taken before any failure leaves)."""
    return [
        e.let("els", composite_parts(e, a(e, "argument"), "record")),
        tm.gather_let(e, "pp_ec"),
        *[
            tm.part_opt(
                e,
                "pp_ec",
                n,
                cve_t(e),
                lambda f, i=i, n=n: [
                    e.let(n, unwrap_or(e, e.call_m(e.v("els"), "get", tm.index_key(e, e.int_of(i))), f))
                ],
            )
            for i, n in enumerate(names)
        ],
        tm.fail_gathered(e, "pp_ec", fail_ret(e)),
        *[tm.part_value(e, n) for n in names],
        *const_arg(e, label, e.v(names[1]), "key", "key"),
    ]


def _field_of_key(e, label):
    """Host statements binding `c` to the field `key` of the constructor's record, else erroring out."""
    return [
        e.let(
            "cf",
            tm.member_find(
                e,
                acc(e, xx(e), in_(e, "rt"), "rt_m", "caps"),
                lt(e, "rfield"),
                lambda m: _field_access(e, m, "key"),
                e.v("key"),
            ),
        ),
        e.if_only(
            e.not_(e.fld(e.v("cf"), "is_some")),
            ret_m(e, err_cve(e, loc(e), e.cat(e.s(label + ": no field "), key_str(e, e.v("key"))))),
        ),
        e.let("c", e.fld(e.v("cf"), "value", "m")),
    ]


def takef_parts(e):
    """The `takef` constructor's call: `(h, key)`, `h` the record handle (a variable reference): the field `key`
    taken out of its place (a field that drops: through its type's element aspect, the value owned by the taker; a
    plain field: its place, read where the result is bound)."""
    return [
        *_pair_parts(e, "record take", ["hcv", "kcv"]),
        *_field_of_key(e, "record take"),
        *place_lets(e, "pl", e.v("hcv"), e.v("c"), acc(e, xx(e), in_(e, "rt"), "rt_m", "pst"), "ty", fail_ret(e)),
        e.if_only(_field_access(e, e.v("c"), "drops"), e.ret(_elem_fn(e, "elem_take_fn", p("cv", e.v("pl"))))),
        ret_m(e, ok_cve(e, e.v("pl"))),
    ]


def rest_parts(e):
    """The `rest` constructor's call: `(h, key)`: every field that drops but `key` taken out of its place and
    dropped, then the record freed (the field `key` was taken out before)."""
    return [
        *_pair_parts(e, "record take", ["hcv", "kcv"]),
        e.let("codes", e.list_new(code_t(e))),
        e.push(e.v("codes"), cve_code(e, e.v("hcv"))),
        *tm.parts_each(e, fail_ret(e), "rf", lambda part: _drop_fields_loop(e, part, e.v("hcv"), e.v("key"))),
        e.push(
            e.v("codes"),
            cve_code(
                e,
                staged_in(
                    e,
                    e.call(
                        up(e, e.fld(e.v("heap"), "free"), BODY_MOD),
                        conv(
                            e,
                            up(e, e.v("ptr_cast"), BODY_MOD),
                            e.mb.as_(graft(e, e.v("hcv")), e.lower(acc(e, xx(e), in_(e, "rt"), "rt_m", "pst"))),
                            e.lower(in_(e, "pv")),
                        ),
                    ),
                ),
            ),
        ),
        ret_m(e, ok_cve(e, cv_no(e, codes_seq(e, e.v("codes"))))),
    ]


def take_parts(e):
    """The `take` constructor's call: `(r, key)`: the owned record `r` consumed (cast to the owned type `ot`: a
    binding's reference moves it, so a use of the binding after is an error), its field `key` taken out and yielded,
    every other field that drops dropped and the record freed. The field is checked before the record is moved."""

    def taken(result):
        # the field is taken into a binding before the rest drops and the record is freed; a field that drops leaves
        # the block by its move
        return e.mb.labeled(
            "m",
            e.seq(
                e.let("__h", graft(e, e.v("hcv"))),
                e.let("__v", e.call(e.lower(e.v("takef")), e.tup(e.v("__h"), graft(e, e.v("kcv"))))),
                e.call(e.lower(e.v("rest")), e.tup(e.v("__h"), graft(e, e.v("kcv")))),
                e.mb.return_to("m", result),
            ),
        )

    return [
        *_pair_parts(e, "record take", ["rcv", "kcv"]),
        *_field_of_key(e, "record take"),
        e.let("ocv", unwrap_or(e, cast_value(e, xx(e), loc(e), in_(e, "ot"), e.v("rcv")), fail_ret(e))),
        e.let("hcv", retag_values(e, e.v("ocv"), in_(e, "rt"))),
        *[
            e.let(n, lower_wrap(e, mk(e, "rctor_" + n, *[p(f, in_(e, f)) for f in ["size"] + CTOR_TYPES])))
            for n in ["takef", "rest"]
        ],
        *call_result(
            e,
            unwrap_cve_m(
                e,
                const_eval_in(
                    e,
                    xx(e),
                    loc(e),
                    e.if_else(
                        _field_access(e, e.v("c"), "drops"),
                        e.mb.as_(e.stage(taken(e.call(e.fld(e.v("__v"), "move"), e.tup()))), e.mb.types_expr()),
                        e.mb.as_(e.stage(taken(e.v("__v"))), e.mb.types_expr()),
                    ),
                ),
            ),
        ),
    ]


def ctor_type(e, x, obj, desc, call_stmts, extra_fields):
    """A constructor type `obj`: a constant callable (its lowering wrapper in host code, its empty, the function
    value, in a body) whose call emits
    the code of `call_stmts` (host statements) over the record's types and `extra_fields`; two are equal when they
    are the same constructor over equal record types."""
    spec = [("size", e.mb.types_int())] + [(f, ty(e)) for f in CTOR_TYPES] + extra_fields
    fields = [p(f, ft) for f, ft in spec]
    def_iface(e, x, obj + "_m", *fields)
    def_obj(e, x, obj, desc, e.rec(*fields))
    x.append(e.impl_interface(e.v(obj), t(e, obj + "_m"), *[p(f, in_(e, f)) for f, _ in spec]))
    self_type(
        e,
        x,
        obj,
        e.s(desc),
        e.aspect_dispatch(asp_id(e, "function")),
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
                    is_equal(
                        e,
                        xx(e),
                        in_(e, "rt"),
                        acc(e, xx(e), a(e, "other"), obj + "_m", "rt"),
                    ),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v(obj),
            asp_iface(e, "function"),
            p("call", body(e, *call_stmts)),
            p("exception_type", e.option_type_lowered_none()),
        )
    )
    return spec


def rctor(e, x, tg):
    """The record constructor types: `rctor_new` (allocate, store the fields, yield the raw record), `rctor_store`,
    `rctor_drop`, and `rctor_take` (the consuming field take, over the owned type `ot`) with its two halves over the
    record handle, `rctor_takef` (the field taken out) and `rctor_rest` (the other fields dropped, the record freed)."""

    def new_parts():
        return [
            e.let(
                "store",
                lower_wrap(
                    e,
                    mk(
                        e,
                        "rctor_store",
                        *[p(f, in_(e, f)) for f in ["size"] + CTOR_TYPES],
                    ),
                ),
            ),
            *call_result(
                e,
                staged_in(
                    e,
                    e.mb.labeled(
                        "m",
                        e.seq(
                            # the allocation as the struct's pointer: the handle's representation
                            e.let(
                                "__p",
                                conv(
                                    e,
                                    up(e, e.v("ptr_cast"), BODY_MOD),
                                    alloc(e, tg, e.lower(in_(e, "size"))),
                                    e.lower(acc(e, xx(e), in_(e, "rt"), "rt_m", "pst")),
                                ),
                            ),
                            e.call(
                                e.lower(e.v("store")),
                                e.tup(e.v("__p"), graft(e, a(e, "argument"))),
                            ),
                            e.mb.return_to("m", e.mb.as_(e.v("__p"), e.lower(in_(e, "rt")))),
                        ),
                    ),
                ),
            ),
        ]

    ctor_type(e, x, "rctor_store", "record constructor store", store_parts(e, "record"), [])
    ctor_type(e, x, "rctor_drop", "record constructor drop", drop_parts(e), [])
    ctor_type(e, x, "rctor_new", "record constructor new", new_parts(), [])
    ctor_type(e, x, "rctor_takef", "record constructor take field", takef_parts(e), [])
    ctor_type(e, x, "rctor_rest", "record constructor take rest", rest_parts(e), [])
    ctor_type(e, x, "rctor_take", "record constructor take", take_parts(e), [("ot", ty(e))])


def types_of_record_cv(e, label, cv, bind):
    """Host statements binding `bind` to the map of field key to declared type of the constant record of types
    `cv`, else erroring out (every field's type is taken before the errors of all of them leave)."""
    return [
        e.let(bind + "_rk", lookup(e, xx(e), cve_type(e, cv), asp_iface(e, "record"))),
        e.if_only(
            e.not_(e.fld(e.v(bind + "_rk"), "is_some")),
            ret_m(e, err_cve(e, loc(e), label + ": fields must be a record of types")),
        ),
        e.let(bind, e.map_new(e.mb.types_constkey(), ty(e))),
        *tm.parts_each(
            e,
            fail_ret(e),
            bind,
            lambda part: e.foreach(
                bim(
                    e,
                    asp_iface(e, "record"),
                    "take_fields",
                    e.fld(e.v(bind + "_rk"), "value"),
                    e.rec(p("xx", xx(e)), p("loc", loc(e)), p("value", cve_value(e, cv))),
                ),
                bind + "_en",
                part.block(
                    *const_type_arg(
                        e,
                        label,
                        unwrap_or(e, e.fld(e.v(bind + "_en"), "value"), part.fail),
                        bind + "_ty",
                        part.fail,
                    ),
                    e.call_m(
                        e.v(bind),
                        "put",
                        e.tup(e.fld(e.v(bind + "_en"), "key"), e.v(bind + "_ty")),
                    ),
                ),
            ),
        ),
    ]


def types_of_struct(e, label, st, bind, fail):
    """Host statements binding `bind` to the map of field key to declared type of the struct type `st` (an
    `llvm.record`), else leaving by `fail` (a `Fail`)."""
    return [
        e.let(bind + "_rk", lookup(e, xx(e), st, asp_iface(e, "record"))),
        e.if_only(
            e.not_(e.fld(e.v(bind + "_rk"), "is_some")),
            fail(label + ": struct must be a record type (llvm.record)"),
        ),
        e.let(bind, e.map_new(e.mb.types_constkey(), ty(e))),
        e.foreach(
            bim0(
                e,
                asp_iface(e, "record"),
                "field_types",
                e.fld(e.v(bind + "_rk"), "value"),
            ),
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
    ]


def fields_parts(e, label, tmap, fail):
    """Host statements laying out the fields `tmap` (a map of field key to declared type): bind `caps` (the
    `rfield` list), `st` (the struct of the stored types, the layout), `size`, and `rtt` (the record handle type, a
    type value). Every field is checked before the errors of all of them leave by `fail` (a `Fail`)."""
    parts = []
    parts.append(e.let("fl", e.rec(p("v", floor_none(e)))))
    parts.append(e.let("caps", e.list_new(lt(e, "rfield"))))
    parts.append(e.let("stored", e.map_new(e.mb.types_constkey(), ty(e))))
    parts += tm.parts_each(
        e,
        fail,
        "fp",
        lambda part: e.foreach(
            tmap,
            "cent",
            part.block(
                e.let("cname", e.fld(e.v("cent"), "key")),
                e.let("cty", e.fld(e.v("cent"), "value")),
                refuse_borrow_part(
                    e,
                    label,
                    e.cat(e.s("field "), key_str(e, e.v("cname"))),
                    e.v("cty"),
                    part.fail,
                ),
                e.mb.set(
                    e.fld(e.v("fl"), "v"),
                    unwrap_or(
                        e,
                        e.call(
                            e.lower(e.fld(e.v("destructor"), "floor_join")),
                            e.rec(
                                p("xx", xx(e)),
                                p("loc", loc(e)),
                                p("acc", e.fld(e.v("fl"), "v")),
                                p("type", e.v("cty")),
                            ),
                        ),
                        part.fail,
                    ),
                ),
                # a level reference (`L<i>`) field is plain data: its level is the record's floor
                e.let(
                    "cdrops",
                    and_b(
                        e,
                        has_b(e, xx(e), e.v("cty"), drop_i(e)),
                        e.not_(
                            has_b(
                                e,
                                xx(e),
                                e.v("cty"),
                                e.lower(e.fld(e.v("destructor"), "lat_m")),
                            )
                        ),
                    ),
                ),
                e.call_m(e.v("stored"), "put", e.tup(e.v("cname"), e.v("cty"))),
                e.push(
                    e.v("caps"),
                    mk(e, "rfield", p("key", e.v("cname")), p("ty", e.v("cty")), p("drops", e.v("cdrops"))),
                ),
            ),
        ),
    )
    # The layout is the struct of the field types: the target's composite, laid out as C does.
    parts.append(e.let("st", e.call(e.lower(e.fld(e.v("lib"), "h_record")), e.v("stored"))))
    parts.append(e.let("pst", e.call(e.lower(e.fld(e.v("lib"), "h_ptr")), e.v("st"))))
    parts += size_of(e, label, e.v("st"), "size")
    parts.append(
        e.let(
            "rtt",
            e.mb.as_(
                mk(
                    e,
                    "rt",
                    p("caps", e.v("caps")),
                    p("size", e.v("size")),
                    p("floor", e.fld(e.v("fl"), "v")),
                    p("st", e.v("st")),
                    p("pst", e.v("pst")),
                ),
                ty(e),
            ),
        )
    )
    return parts


def ctor(e, obj, extra):
    """A constructor's lowering wrapper (host) of `obj` over the host's `rtt`, `size` and target types, plus the
    `extra` fields (pairs)."""
    return lower_wrap(
        e,
        mk(
            e,
            obj,
            p("size", e.v("size")),
            p("rt", e.v("rtt")),
            p("pv", e.v("pv")),
            *extra,
        ),
    )


def destroy_body(e, dropt_expr, hooks):
    """Host expression: the staged destroy body of the record `rtt`: the `hooks` (host type values: dependencies
    over `rtt`) in order, the owned fields (the `drop` constructor `dropt_expr`, a host type value), then `free`;
    `self` is the record handle."""
    steps = [
        *[e.call(up(e, hook, BODY_HOST), e.v("self")) for hook in hooks],
        e.call(up(e, dropt_expr, BODY_HOST), e.v("self")),
        e.call(
            up(e, e.fld(e.v("heap"), "free"), BODY_MOD),
            conv(
                e,
                up(e, e.v("ptr_cast"), BODY_MOD),
                e.mb.as_(e.v("self"), up(e, e.v("pst"), BODY_HOST)),
                up(e, e.v("pv"), BODY_HOST),
            ),
        ),
    ]
    return e.stage(e.seq(*steps))


def module_lets(e, x, tg):
    """The module-level imports and types the record machinery lowers (for closure-llvm.atz too)."""
    tg.imports(e, x, heap=True)
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE_SYS)))
    x.append(e.let("lifetimes", e.import_local("lifetimes", lifetimes.FILE_SYS)))
    x.append(e.let("values", e.import_local("values", values.FILE)))
    bind_value_aspects(e, x)
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    x.append(e.let("void", e.fld(e.v("lib"), "void")))
    x.append(e.let("i32", e.fld(e.v("lib"), "i32")))
    x.append(e.let("pv", e.call(e.fld(e.v("lib"), "ptr"), e.v("void"))))
    x.append(e.let("ptr_cast", e.fld(e.v("lib"), "ptr_cast")))
    x.append(e.let("ptr_to_int", e.fld(e.v("lib"), "ptr_to_int")))
    x.append(e.let("int_to_ptr", e.fld(e.v("lib"), "int_to_ptr")))
    # the null pointer: a declaration
    x.append(
        e.let(
            "null_v",
            e.call(e.fld(e.v("lib"), "ref_fn"), e.rec(p("ref", e.s("null")), p("ty", e.v("pv")))),
        )
    )


def host_lets(e):
    """Host statements binding the target types the constructors take."""
    return [e.let("pv", e.lower(e.v("pv")))]


def _owned_result(e, destroy, take):
    """Host statements ending the const function: its constant result, the owned type over the host's `rtt` with
    its destroy body `destroy` (a host stage expression), its borrow types and `new` (`newt`); with `take`, the
    consuming field take over the owned type too (`taket`)."""
    out = [
        e.let("__ft", e.list_new(ty(e))),
        e.foreach(e.v("tmap"), "__fe", e.push(e.v("__ft"), e.fld(e.v("__fe"), "value"))),
        e.let(
            "__owned",
            e.call(
                e.lower(e.fld(e.v("destructor"), "h_owning_elems")),
                # the record moves (is shared) when every field does
                e.rec(p("under", e.v("rtt")), p("destroy", destroy), p("new", e.v("newt")), p("elems", e.v("__ft"))),
            ),
        ),
    ]
    extra = []
    if take:
        out.append(e.let("taket", ctor(e, "rctor_take", [p("ot", e.fld(e.v("__owned"), "type"))])))
        extra.append(("take", e.v("taket")))
    out.append(
        tm.const_result(
            e,
            *[(f, e.fld(e.v("__owned"), f)) for f in ["type", "ref", "mut"]],
            ("new", e.fld(e.v("__owned"), "new")),
            *extra,
        )
    )
    return out


def _type(e, x):
    """`record.type`: the layout, the destroy dependency, the owned type (in the staged result) and `new`."""
    parts = []
    parts += argument_fields(e, "record.type", "fields")
    parts += host_lets(e)
    parts += types_of_record_cv(e, "record.type", field(e, e.v("fields"), "fields"), "tmap")
    parts += fields_parts(e, "record.type", e.v("tmap"), fail_ret(e))
    parts.append(e.let("dropt", ctor(e, "rctor_drop", [])))
    parts.append(e.let("newt", ctor(e, "rctor_new", [])))
    parts += _owned_result(e, destroy_body(e, e.v("dropt"), []), True)
    const_fn(
        e,
        x,
        "type_b",
        "record.type",
        body(e, *parts),
        result=owner_result(("new", "wrapper"), ("take", "wrapper")),
        arg=("rec", [("fields", ("keyed", "type"))]),
    )


def _over(e, x):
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
    parts += host_lets(e)
    parts += const_type_arg(e, "record.over", a(e, "argument"), "struct")
    parts += types_of_struct(e, "record.over", e.v("struct"), "tmap", fail_ret(e))
    parts += fields_parts(e, "record.over", e.v("tmap"), fail_ret(e))
    parts.append(e.let("dropt", ctor(e, "rctor_drop", [])))
    parts.append(e.let("storet", ctor(e, "rctor_store", [])))
    parts.append(e.let("destroy", e.mb.as_(destroy_body(e, e.v("dropt"), []), e.mb.types_expr())))
    # the dependency's body: the staged drop (a stage over host values is a constant)
    parts.append(
        e.let(
            "drop_body",
            e.mb.as_(
                e.stage(e.call(up(e, e.v("dropt"), BODY_HOST), e.v("self"))),
                e.mb.types_expr(),
            ),
        )
    )
    parts.append(
        e.let(
            "drop",
            e.call(
                e.lower(e.fld(e.v("lib"), "h_func_dep")),
                e.rec(
                    p(
                        "name",
                        e.cat(e.s("record_drop_"), ident_of(e, ty_desc(e, e.v("rtt")))),
                    ),
                    p("params", e.list_new(e.mb.types_string(), e.s("self"))),
                    p(
                        "ty",
                        fn_type_of(e, e.lower(e.v("lib")), [e.v("rtt")], e.lower(e.v("void"))),
                    ),
                    p("body", e.v("drop_body")),
                ),
            ),
        )
    )
    parts.append(
        tm.const_result(
            e,
            ("raw", e.v("rtt")),
            ("ptr", e.v("pst")),
            ("store", e.v("storet")),
            ("destroy", e.v("destroy")),
            ("drop", e.v("drop")),
            ("size", e.v("size")),
        )
    )
    const_fn(
        e,
        x,
        "over_b",
        "record.over",
        body(e, *parts),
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


def _owning(e, x):
    """`record.owning({struct, drop})`: the owned type over the record of the struct `struct` (see `record.over`)
    whose destroy runs `drop` (a dependency over `over(struct).raw`) before the owned fields drop and the record is
    freed. `drop` and `struct` are independent: `drop` is checked first, its errors gathered, then the struct's
    layout, a failure of which leaves with them too."""
    label = "record.owning"
    parts = []
    parts += argument_fields(e, label, "fields")
    parts += host_lets(e)
    parts.append(tm.gather_let(e, "ow_ec"))
    wrapper_t = tm.bound_type(e, "wrapper")

    def drop_value(fail):
        return [
            *const_arg(
                e, label, unwrap_or(e, e.call_m(e.v("fields"), "get", e.s("drop")), fail), "wrapper", "drop", fail=fail
            ),
            e.if_only(
                e.not_(has_b(e, xx(e), tm.wrap_type(e, e.v("drop")), asp_iface(e, "function"))),
                fail(label + ": drop must be a dependency over the layout, lowered from an inner level"),
            ),
        ]

    parts.append(tm.part_opt(e, "ow_ec", "drop", wrapper_t, drop_value))
    # the struct's failures leave with the drop's errors gathered so far
    struct_fail = tm.fail_collect(e, "ow_ec", ret_m(e, e.eresult_errs(e.mb.types_cve(), e.v("ow_ec"))))
    parts += const_type_arg(
        e, label, unwrap_or(e, e.call_m(e.v("fields"), "get", e.s("struct")), struct_fail), "struct", struct_fail
    )
    parts += types_of_struct(e, label, e.v("struct"), "tmap", struct_fail)
    parts += fields_parts(e, label, e.v("tmap"), struct_fail)
    parts.append(tm.fail_gathered(e, "ow_ec", fail_ret(e)))
    parts.append(tm.part_value(e, "drop"))
    parts.append(e.let("dropt", ctor(e, "rctor_drop", [])))
    parts.append(e.let("newt", ctor(e, "rctor_new", [])))
    parts += _owned_result(e, destroy_body(e, e.v("dropt"), [e.v("drop")]), False)
    const_fn(
        e,
        x,
        "owning_b",
        label,
        body(e, *parts),
        result=owner_result(("new", "wrapper")),
        arg=("rec", [("struct", "type"), ("drop", "wrapper")]),
    )


def module(e):
    tg = TargetLlvm()
    x = []
    module_lets(e, x, tg)
    rfield(e, x)
    rt(e, x, "record")
    rctor(e, x, tg)
    _type(e, x)
    _over(e, x)
    _owning(e, x)
    x.append(e.finish(e.v("d")))
    x.append(
        e.ret(
            e.rec(
                *[p(n, e.fld(e.v(n + "_b"), "func")) for n in ["type", "over", "owning"]],
                # the handle type's interface (size, fields, struct), for a library reading an `over` result
                p("handle_m", t(e, "rt_m")),
            )
        )
    )

    return x
