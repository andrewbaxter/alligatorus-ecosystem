"""webidl-llvm.atz: WebIDL binding hooks for the llvm target compiled for wasm32 (wasm imports from the `webidl`
module).

Handles are typed by interface: `handle(name)` yields `{raw, type, ...}` for an interface name (`handle_any()` for any
handle: unions, mixins, callbacks and strings JS hands over as handles). `raw` is the handle as a plain value, an i32 by
representation that converts only to its ancestors in the spec's inheritance (`Element` passes where a `Node` is
expected, never the reverse) and to i32, and is made from nothing: no value (an i32, an ancestor's handle) converts into
it. `type` is destructor.atz's owned type over it, whose destroy function is the `webidl.release` import (webidl-js.atz
frees the table slot); its adopting type stays in this module, so a handle exists only as a hook made it. A hook's
parameters take the raw handle of their interface (a borrowed use: an owned handle's binding converts through its
reference); a hook returning a handle yields an owned one of the returned interface, released when the binding holding
it is dropped (a handle kept for the app's lifetime is held where the app keeps its state: a global static block holding
an option of it). The downcast is a hook: `cast({iface})` takes any handle and yields an option of a new owned handle of
`iface` (none when the handle's object does not implement the interface: JS tests its prototype chain), the argument
staying the caller's. Its borrow form, `cast_ref({iface})`, makes no handle: it takes a borrow of any handle and
yields what `match` reads as an option of a shared borrow of `iface`'s owned handle over the same handle place, with
the argument's provenance (lifetimes.atz: binding the payload borrows the argument's root, so it cannot outlive the
handle), one JS test and no new table slot; bound, it borrows the argument's root for the binding's life (borrows.py's
`payload_borrow_bind`), and it never leaves its function or a call past the argument's borrow. A string or buffer
argument is two parameters, `(ptr(u8), usize)` (its pointer and byte length, the address-sized integer: an i32 on
wasm32, what webidl-js.atz's glue reads as a number); `bytes_t` is that pair as one tuple type. An optional or
nullable argument is an option (option-llvm.atz) of the argument's type (`bytes_t` for a string or buffer; an option
of an option when both), the import taking the option's pair: `handle(name)` yields `opt` (the option of the raw
handle), `some` (a const function making one from an owned handle or a borrow of one: the handle as the plain value it
is at the boundary, as a hook argument of the handle type is) and `none` for them; a scalar's or bytes' option is
option-llvm.atz's own. A hook whose result is nullable yields an option of the result (an owned option
over an owned handle or string handle, an option of the scalar otherwise), the import returning the option's pair; it is
read with `match`. A callback hook takes the owned callback by move (closure-llvm.atz's `callback_of`: an owned callable
as the triple of its call function's pointer, its object pointer and its destroy's pointer), whose call function type
must be the callback's signature behind the object pointer (its optional or nullable arguments options likewise), and
yields the owned handle of the callback's name, which owns the closure: the JS side holds the destroy with the handle's
slot and calls it when the handle is released (webidl-js.atz). A listener for one event type (`callback` with the
type as `member`, "" for any event) takes a callback over the event's static interface (webidl.atz `h_event_iface`):
a handler of another interface does not convert.
"""

from .. import target_mb as tm
from ..llvm.extern import bind_types
from ..memory import borrows, lifetimes
from ..core import values
from ..memory import destructor
from ..eco_mb import p
from ..target_mb import (
    a,
    acc,
    and_b,
    asp_id,
    asp_iface,
    bim,
    bim0,
    bind_empty,
    body,
    bool_t,
    boundary_arg,
    call_result,
    callable_type,
    can_cast_from_self,
    cast_from_self,
    cast_to_panic,
    cast_value,
    code_none,
    const_eval_in,
    const_fn,
    const_result,
    fn_type_of,
    count_let,
    count_loop,
    cv_of,
    cve_has,
    cve_t,
    cve_type,
    cve_value,
    def_empty_binding,
    def_iface,
    def_obj,
    dfalse,
    err_cve,
    fn_def,
    fn_impl,
    fn_fails,
    graft,
    handle_binding,
    handle_binds,
    has,
    has_b,
    hf_rec,
    in_,
    int_t,
    is_equal,
    loc,
    loc_t,
    lookup,
    lookup_v,
    lower_wrap,
    lv,
    mk,
    no_cast_to,
    ok_cve,
    or_b,
    outer,
    push,
    ret_m,
    retag_values,
    self_type,
    str_,
    t,
    fail_err,
    as_er,
    ty,
    ty_desc,
    type_aspect,
    unwrap_cve_m,
    must_ok,
    unwrap_m,
    up,
    variant_is,
    xx,
    xx_t,
)
from .webidl import CALLBACK_BOUNDARY, MKINDS, TKINDS, kind_eq, kind_name


def _callback_triple(e, callt):
    """The types of a callback hook's boundary parameters (`CALLBACK_BOUNDARY`, all i32 at the boundary): the
    pointer to the call function of type `callt` (`ptr(callt)`: a function pointer, a table index on wasm32), the
    object pointer, then the pointer to the object's destroy (`ptr(fn([ptr(void)], void))`)."""
    typed = [
        e.call(e.lower(e.fld(e.v("target"), "h_ptr")), callt),
        e.lower_v("t_pv"),
        e.call(
            e.lower(e.fld(e.v("target"), "h_ptr")),
            e.call(
                e.lower(e.fld(e.v("target"), "h_fn")),
                e.rec(p("params", e.list_new(ty(e), e.lower_v("t_pv"))), p("ret", e.lower_v("t_void"))),
            ),
        ),
    ]
    assert len(typed) == len(CALLBACK_BOUNDARY)
    return typed


def _target_imports(e):
    """The target module as `target` (the llvm target built for wasm32) and its wasm32 extension as `wasm32` (the
    imports)."""
    return [
        e.let("target", e.import_local("llvm", "llvm-ir-22.atz")),
        e.let("wasm32", e.import_local("wasm32", "llvm-wasm32.atz")),
    ]


MODULE = "webidl"
# the import of the JS global object (a Window handle): a set of its own, not a hook kind
GLOBAL = "global"


def _target_of(e):
    """Field accessor over the target binding `target` (the llvm target), for the type bindings (`bind_types`)."""
    return lambda name: e.fld(e.v("target"), name)


# The hook kinds webidl-llvm.atz offers as const functions (`webidl.op`, ...): webidl.atz's `mkind` variants but
# `global` (the global object is `webidl.global`'s own import, by name).
HOOK_KINDS = [k for k in MKINDS if k != "global"]

# The wasm type of a scalar or handle parameter by its abi kind (a string or buffer is its pointer and length, or
# the bytes record when it may be absent: the caller's choice), and of a result (a string or handle result is the
# new handle's i32; a buffer result is refused by `sig`).
WPARAM_TYPES = [
    ("handle", "t_i32"),
    ("bool", "t_i1"),
    ("i8", "t_i8"),
    ("u8", "t_u8"),
    ("i16", "t_i16"),
    ("u16", "t_u16"),
    ("i32", "t_i32"),
    ("u32", "t_u32"),
    ("i64", "t_i64"),
    ("u64", "t_u64"),
    ("f32", "t_f32"),
    ("f64", "t_f64"),
]
WRET_TYPES = [("void", "t_void"), ("str", "t_i32")] + WPARAM_TYPES


def _kind_is(e, *kinds):
    return variant_is(e, in_(e, "kind"), *kinds)


def _kind_type(e, kind, pairs, what):
    """The wasm type `kind` maps to in `pairs` (a module type let, lowered); a kind outside them is impossible here
    (the callers decide strings, buffers and void before)."""
    return e.match_of(
        kind,
        "__k",
        e.mb.panic(e.s("webidl: no " + what + " type for the kind")),
        *[p(k, e.mb.as_(e.lower_v(t), ty(e))) for k, t in pairs],
    )


def _webidl(e, fn):
    return e.lower(e.fld(e.v("webidl"), fn))


def _opt_str(e):
    return e.call(e.mb.types_option(), str_(e))


def _opt_types(e, elem, fail):
    """In a hook's host code: option-llvm.atz's types record over the element type `elem` (option.types); its errors
    leave by `fail`."""
    return tm.unwrap_or(
        e,
        e.call(e.lower(e.fld(e.v("option"), "types")), e.rec(p("xx", xx(e)), p("loc", loc(e)), p("elem", elem))),
        fail,
    )


def _opt_param(e, out, ap, base, fail):
    """Host statements pushing to `out` the parameter type of the argument `ap`: `base` (the argument's own type),
    in an option when the argument is nullable, in another when it is optional (the import takes the pairs, the
    optional's tag first); the options' errors leave by `fail`."""
    return e.seq(
        e.let("vt", e.rec(p("v", base))),
        e.if_only(
            e.call_m(ap, "nullable", e.tup()),
            e.mb.set(
                e.fld(e.v("vt"), "v"),
                e.fld(_opt_types(e, e.fld(e.v("vt"), "v"), fail), "type"),
            ),
        ),
        e.if_only(
            e.call_m(ap, "optional", e.tup()),
            e.mb.set(
                e.fld(e.v("vt"), "v"),
                e.fld(_opt_types(e, e.fld(e.v("vt"), "v"), fail), "type"),
            ),
        ),
        push(e, out, e.fld(e.v("vt"), "v")),
    )


def _raw_of(e, name):
    """In a hook's host code: the raw handle type of the interface `name` (an option: none is any handle; an i32 by
    representation), carrying its ancestors' names (so the type needs no spec table where it is used).
    """
    return e.mb.as_(
        mk(
            e,
            "wi_raw",
            p("name", name),
            p("under", e.lower(e.v("t_i32"))),
            p(
                "ancestors",
                e.match_of(
                    name,
                    "n",
                    None,
                    p(
                        "some",
                        e.call(
                            _webidl(e, "ancestors"),
                            e.rec(p("table", _webidl(e, "spec")), p("iface", e.v("n"))),
                        ),
                    ),
                    p("none", e.list_new(str_(e))),
                ),
            ),
        ),
        ty(e),
    )


def _handle_types(e, name):
    """In a hook's host code: `{type, own}` of the interface `name` (a host expression), destructor.atz's owned type
    over its raw handle type, destroyed by the release dependency (plain types: destructor.owned_of).
    """
    return e.call(
        e.lower(e.fld(e.v("destructor"), "owned_of")),
        e.rec(
            p("xx", xx(e)),
            p("loc", loc(e)),
            p("under", _raw_of(e, name)),
            p("destroy", e.stage(e.call(up(e, e.v("release_dep"), 2), e.v("self")))),
            # a host object handle: of the browser's one thread
            p("elems", e.list_new(ty(e))),
        ),
    )


def _handle_result(e):
    """The result of `webidl.handle`/`handle_any` over the host bindings `raw` and `hr` (`_handle_types`): the types
    and the raw handle's option with its constructors (`some` converting its argument as the boundary does).
    """
    return [
        e.let("optr", _opt_types(e, e.v("raw"), tm.fail_ret(e))),
        e.let(
            "some_w",
            lower_wrap(
                e,
                mk(
                    e,
                    "wi_some",
                    p("elem", e.v("raw")),
                    p("some", e.fld(e.v("optr"), "some")),
                ),
            ),
        ),
        const_result(
            e,
            ("raw", e.v("raw")),
            ("type", e.fld(e.v("hr"), "type")),
            ("ref", e.fld(e.v("hr"), "ref")),
            ("mut", e.fld(e.v("hr"), "mut")),
            ("opt", e.fld(e.v("optr"), "type")),
            ("some", e.v("some_w")),
            ("none", e.fld(e.v("optr"), "none")),
        ),
    ]


def _some_type(e, x):
    """`wi_some{elem, some}`: the constructor of an option over the raw handle type `elem` from a hook argument: its
    argument converted as a hook's argument of the handle type is (an owned handle or a borrow of one as the plain
    handle: `boundary_arg`), then option-llvm.atz's `some`."""
    def_iface(e, x, "wi_some_m")
    def_obj(
        e,
        x,
        "wi_some",
        "webidl handle option constructor",
        e.rec(p("elem", ty(e)), p("some", e.mb.eval_value())),
    )
    self_type(
        e,
        x,
        "wi_some",
        e.cat(e.s("webidl some of "), ty_desc(e, in_(e, "elem"))),
        e.aspect_dispatch(asp_id(e, "function"), asp_id(e, "bind")),
        can_cast_from_self(e),
        cast_from_self(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "wi_some_m"))),
    )
    x.append(
        e.impl_interface(
            e.v("wi_some"),
            e.mb.eval_aspect_bind(),
            p("bind", bind_empty(e, "wiebinding")),
        )
    )
    x.append(e.impl_interface(e.v("wi_some"), t(e, "wi_some_m")))
    x.append(
        e.impl_interface(
            e.v("wi_some"),
            asp_iface(e, "function"),
            p(
                "call",
                body(
                    e,
                    e.let("pv", boundary_arg(e, a(e, "argument"))),
                    *call_result(
                        e,
                        unwrap_cve_m(
                            e,
                            const_eval_in(
                                e,
                                xx(e),
                                loc(e),
                                e.stage(e.call(e.lower(in_(e, "some")), graft(e, e.v("pv")))),
                            ),
                        ),
                    ),
                ),
            ),
            p("exception_type", e.option_type_lowered_none()),
        )
    )


def _name_arg(e, what):
    """Host statements of a const function `what` taking an interface name: `name`, the constant string argument."""
    return [
        e.let("argv", a(e, "argument")),
        e.if_only(
            e.not_(cve_has(e, e.v("argv"))),
            ret_m(e, err_cve(e, loc(e), what + ": argument has no value")),
        ),
        e.if_only(
            e.not_(
                has_b(
                    e,
                    xx(e),
                    cve_type(e, e.v("argv")),
                    e.mb.eval_aspect_string_const(),
                )
            ),
            ret_m(
                e,
                err_cve(
                    e,
                    loc(e),
                    what + ": the interface name must be a constant string",
                ),
            ),
        ),
        e.let(
            "name",
            bim(
                e,
                e.mb.eval_aspect_string_const(),
                "get",
                lookup_v(
                    e,
                    xx(e),
                    cve_type(e, e.v("argv")),
                    e.mb.eval_aspect_string_const(),
                ),
                cve_value(e, e.v("argv")),
            ),
        ),
    ]


def _handle_fn(e, x):
    """`webidl.handle(name)`: a const function yielding the handle types of the interface `name`, `{raw, type, ref,
    mut, opt, some, none}`: the raw handle type (one per name: any two are the same type), destructor.atz's owned type
    over it (destroyed by the release import), its borrow types, and the raw handle's option with its constructors.
    The adopting type stays here: a handle is made only by a hook (`wi_adopt`, `_handle_adopter`), the global's by
    `_global_hook`."""
    const_fn(
        e,
        x,
        "handle_b",
        "webidl.handle",
        body(
            e,
            *_name_arg(e, "webidl.handle"),
            e.let("raw", _raw_of(e, e.opt_some(str_(e), e.v("name")))),
            e.let("hr", _handle_types(e, e.opt_some(str_(e), e.v("name")))),
            *_handle_result(e),
        ),
        d="d_ops",
    )
    # `webidl.handle_any()`: the handle types of any interface (unions, mixins and the rest JS hands over as a
    # handle), above every named one.
    const_fn(
        e,
        x,
        "handle_any_b",
        "webidl.handle_any",
        body(
            e,
            e.let("raw", _raw_of(e, e.opt_none(str_(e)))),
            e.let("hr", _handle_types(e, e.opt_none(str_(e)))),
            *_handle_result(e),
        ),
        d="d_ops",
    )


def _global_hook(e, x):
    """`webidl.global_hook(())`: a const function of this module only yielding `{hook}`, the owning hook (`wret`) of
    the `global` import (`() -> i32`, the JS global object's handle: a Window, adopted by `_handle_adopter` here, in
    this module's own host code; no adopter leaves the module)."""
    const_fn(
        e,
        x,
        "global_hook_b",
        "webidl.global_hook",
        body(
            e,
            e.let("gty", fn_type_of(e, e.lower(e.v("target")), [], e.mb.as_(e.lower_v("t_i32"), ty(e)))),
            e.let(
                "gity",
                e.call(
                    e.lower(e.fld(e.v("wasm32"), "h_import_t")),
                    e.rec(p("module", e.s(MODULE)), p("name", e.s(GLOBAL)), p("ty", e.v("gty"))),
                ),
            ),
            const_result(
                e,
                (
                    "hook",
                    mk(
                        e,
                        "wret",
                        p("ity", e.v("gity")),
                        p("name", e.s(GLOBAL)),
                        p("take", e.b(False)),
                        p("adopt", _handle_adopter(e, e.opt_some(str_(e), e.s("Window")))),
                    ),
                ),
            ),
        ),
        d="d_ops",
    )


def _raw_type(e, x):
    """`wi_raw`: a handle of an interface as a plain value: an i32 by representation (`under`) that converts to i32
    and to the raw handle of any ancestor interface (the spec's `parent` chain; the any handle, name none, is above
    all), and is made from nothing else: a handle value comes only from an import (`wi_adopt`). Two are the same type
    when their names are."""
    desc = "webidl handle"
    def_iface(e, x, "wi_raw_m", p("name", _opt_str(e)))
    def_obj(
        e,
        x,
        "wi_raw",
        desc,
        e.rec(
            p("name", _opt_str(e)),
            p("under", ty(e)),
            p("ancestors", e.list_type(str_(e))),
        ),
    )
    x.append(e.impl_interface(e.v("wi_raw"), t(e, "wi_raw_m"), p("name", in_(e, "name"))))

    def name_text(name):
        return e.match_of(name, "__n", None, p("some", e.v("__n")), p("none", e.dstr("(any)")))

    def same_name(x_, y_):
        return e.match_of(
            x_,
            "__a",
            None,
            p(
                "some",
                e.match_of(
                    y_,
                    "__b",
                    None,
                    p("some", e.eq(e.v("__a"), e.v("__b"))),
                    p("none", dfalse(e)),
                ),
            ),
            p(
                "none",
                e.match_of(
                    y_,
                    "__b",
                    None,
                    p("some", dfalse(e)),
                    p("none", e.mb.as_(e.b(True), bool_t(e))),
                ),
            ),
        )

    self_type(
        e,
        x,
        "wi_raw",
        e.cat(e.s("webidl handle "), name_text(in_(e, "name"))),
        e.mb.if_of(
            [
                (
                    e.eq(a(e, "key"), asp_id(e, "bind")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), asp_id(e, "initial_bind")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), lv(e, "wi_raw_m_id")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
            ],
            type_aspect(e, xx(e), in_(e, "under"), a(e, "key")),
        ),
        # From itself only: an i32 never becomes a handle, nor an ancestor's handle a descendant's (the checked
        # downcast is the `cast` hook kind, a new handle the JS side made after testing the object's interface).
        can_cast_from_self(e),
        cast_from_self(e),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), in_(e, "under"), a(e, "dest_type")),
                ret_m(e, e.mb.as_(e.b(True), bool_t(e))),
            ),
            e.if_only(
                e.not_(has(e, xx(e), a(e, "dest_type"), "wi_raw_m")),
                ret_m(e, dfalse(e)),
            ),
            e.let(
                "of",
                e.match_of(
                    acc(e, xx(e), a(e, "dest_type"), "wi_raw_m", "name"),
                    "n",
                    None,
                    p("some", e.v("n")),
                    p("none", ret_m(e, e.mb.as_(e.b(True), bool_t(e)))),
                ),
            ),
            e.foreach(
                in_(e, "ancestors"),
                "an",
                e.if_only(e.eq(e.v("an"), e.v("of")), ret_m(e, e.mb.as_(e.b(True), bool_t(e)))),
            ),
            e.ret(dfalse(e)),
        ),
        body(e, e.ret(ok_cve(e, retag_values(e, a(e, "cv"), a(e, "dest_type"))))),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "wi_raw_m"),
                    same_name(in_(e, "name"), acc(e, xx(e), a(e, "other"), "wi_raw_m", "name")),
                )
            ),
        ),
    )
    handle_binding(e, x, "wi_raw_b", desc + " binding")
    handle_binds(e, x, "wi_raw", "under", "wi_raw_b", desc)


def _adopt_type(e, x):
    """`wi_adopt{under, via, own}`: what a hook makes of an import's result, a callable of this module only (an app
    never turns a value into a handle): its argument converted to `under` (the boundary's type), a runtime value
    viewed as `via` (values.atz's retag: the raw handle type of the result's interface, an i32 by representation),
    then converted to `own` (the handle's adopting type: the result is the owned handle). A scalar result is all three
    its own type."""
    callable_type(
        e,
        x,
        "wi_adopt",
        e.cat(e.s("webidl adopt "), ty_desc(e, in_(e, "own"))),
        [p("under", ty(e)), p("via", ty(e)), p("own", ty(e))],
        None,
        "wiebinding",
        [
            e.let("uv", unwrap_cve_m(e, cast_value(e, xx(e), loc(e), in_(e, "under"), a(e, "argument")))),
            e.if_only(
                e.not_(
                    e.call(
                        e.lower(e.fld(e.v("values"), "is_runtime_value")),
                        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v("uv"))),
                    )
                ),
                ret_m(e, err_cve(e, loc(e), "webidl adopt: only a runtime value becomes a handle")),
            ),
            e.ret(cast_value(e, xx(e), loc(e), in_(e, "own"), retag_values(e, e.v("uv"), in_(e, "via")))),
        ],
    )


def _adopter(e, under, via, own):
    """In a hook's host code: the `wi_adopt` type object over the host type expressions."""
    return mk(e, "wi_adopt", p("under", under), p("via", via), p("own", own))


def _handle_adopter(e, name):
    """In a hook's host code: the `wi_adopt` making an owned handle of the interface `name` (an option: none is any
    handle) of an import's i32."""
    return _adopter(
        e,
        e.lower(e.v("t_i32")),
        _raw_of(e, name),
        e.fld(_handle_types(e, name), "own"),
    )


def _cast_ref_types(e, x):
    """The borrow cast: `wcref{ity, name, src, ptr, opt, some, none, under, owned}`, a `cast_ref` hook (the import
    `ity` named `name`, testing whether any handle's object implements the interface), and `wi_cref{opt, elem}`, what
    its call yields (`nonev` the option's `none` variant).

    The hook takes a borrow of any handle (a reference to an owned handle's binding, a borrow of one): the argument
    converts to `src`, the shared borrow of the any handle (the pointer to a handle's place, an upcast keeping the
    argument's provenance: lifetimes.atz), the import tests the handle that place holds, and the result is an option
    of that pointer (`opt` over `ptr`, `some`/`none` its constructors' lowering wrappers): no new handle, one JS call.
    The result's type is a `wi_cref` whose `some` payload is the shared borrow of the interface's owned handle
    (`under` its raw handle, `owned` its owned type) over the same place, with the argument's provenance: binding it
    borrows the argument's root, so it cannot outlive the handle it was cast from. A bound `wi_cref` borrows that root
    itself (`payload_borrow_bind`) until it drops, so `let` binds it; leaving the function, a frame or a call's argument
    hold are the payload borrow's (refused or held as the borrow is)."""
    # The result: the option's representation and match, the `some` payload retagged as the borrow `elem`.
    variant_t = e.mb.builtin("types", "aspect_union_variant")
    def_iface(e, x, "wi_cref_m", p("opt", ty(e)), p("elem", ty(e)))
    def_obj(e, x, "wi_cref", "webidl borrow cast", e.rec(p("opt", ty(e)), p("elem", ty(e)), p("nonev", variant_t)))
    x.append(e.impl_interface(e.v("wi_cref"), t(e, "wi_cref_m"), p("opt", in_(e, "opt")), p("elem", in_(e, "elem"))))
    union_t = asp_iface(e, "union")
    self_type(
        e,
        x,
        "wi_cref",
        e.cat(e.s("webidl borrow cast to "), ty_desc(e, in_(e, "elem"))),
        e.mb.if_of(
            [
                (e.eq(a(e, "key"), asp_id(e, "union")), e.opt_some(e.mb.types_aspect(), outer(e))),
                (e.eq(a(e, "key"), lv(e, "wi_cref_m_id")), e.opt_some(e.mb.types_aspect(), outer(e))),
                # bound tracked (borrows.py's `payload_borrow_bind`), never assigned (the new value's borrow would
                # not be registered: bind another)
                (e.eq(a(e, "key"), asp_id(e, "bind")), e.opt_some(e.mb.types_aspect(), outer(e))),
                (e.eq(a(e, "key"), asp_id(e, "initial_bind")), e.opt_some(e.mb.types_aspect(), outer(e))),
                (e.eq(a(e, "key"), asp_id(e, "set")), e.opt_none(e.mb.types_aspect())),
                # leaving its function, escaping into a frame and a call's argument hold are the payload borrow's
                *[
                    (
                        e.eq(a(e, "key"), e.lower(e.fld(e.v("values"), aid))),
                        type_aspect(e, xx(e), in_(e, "elem"), a(e, "key")),
                    )
                    for aid in ["leaves_id", "escape_id", "arg_id"]
                ],
            ],
            type_aspect(e, xx(e), in_(e, "opt"), a(e, "key")),
        ),
        can_cast_from_self(e),
        cast_from_self(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "wi_cref_m"),
                    and_b(
                        e,
                        is_equal(e, xx(e), in_(e, "opt"), acc(e, xx(e), a(e, "other"), "wi_cref_m", "opt")),
                        is_equal(e, xx(e), in_(e, "elem"), acc(e, xx(e), a(e, "other"), "wi_cref_m", "elem")),
                    ),
                )
            ),
        ),
    )

    def inner():
        return lookup_v(e, xx(e), in_(e, "opt"), union_t)

    def inner_call(method):
        return bim(
            e,
            union_t,
            method,
            inner(),
            e.rec(
                p("xx", xx(e)),
                p("loc", loc(e)),
                p("base", retag_values(e, a(e, "base"), in_(e, "opt"))),
                p("variant_index", a(e, "variant_index")),
            ),
        )

    x.append(
        e.impl_interface(
            e.v("wi_cref"),
            union_t,
            p(
                "variants",
                e.list_new(
                    e.mb.builtin("types", "aspect_union_variant"),
                    e.call(
                        e.eval_builtin("aspect_union_variant"),
                        e.rec(p("key", e.mb.as_(e.s("some"), e.mb.types_constkey())), p("type", in_(e, "elem"))),
                    ),
                    in_(e, "nonev"),
                ),
            ),
            p("test", body(e, e.ret(inner_call("test")))),
            p(
                "extract",
                body(
                    e,
                    e.let("rx", unwrap_cve_m(e, inner_call("extract"))),
                    e.if_only(
                        e.eq(a(e, "variant_index"), e.int_of(0)),
                        ret_m(e, ok_cve(e, retag_values(e, e.v("rx"), in_(e, "elem")))),
                    ),
                    e.ret(ok_cve(e, e.v("rx"))),
                ),
            ),
        )
    )
    borrows.payload_borrow_bind(e, x, "wi_cref", in_(e, "opt"), in_(e, "elem"))
    def_iface(e, x, "wcref_m")
    def_obj(
        e,
        x,
        "wcref",
        "webidl borrow cast hook",
        e.rec(
            p("ity", ty(e)),
            p("name", str_(e)),
            p("src", ty(e)),
            p("ptr", ty(e)),
            p("opt", ty(e)),
            p("some", e.mb.eval_value()),
            p("none", e.mb.eval_value()),
            p("under", ty(e)),
            p("owned", ty(e)),
        ),
    )
    self_type(
        e,
        x,
        "wcref",
        e.cat(e.s("webidl borrow cast hook "), in_(e, "name")),
        e.aspect_dispatch(asp_id(e, "function"), asp_id(e, "bind")),
        can_cast_from_self(e),
        cast_from_self(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "wcref_m"))),
    )
    x.append(e.impl_interface(e.v("wcref"), e.mb.eval_aspect_bind(), p("bind", bind_empty(e, "wiebinding"))))
    x.append(e.impl_interface(e.v("wcref"), t(e, "wcref_m")))
    x.append(
        e.impl_interface(
            e.v("wcref"),
            asp_iface(e, "function"),
            p(
                "call",
                body(
                    e,
                    e.let("sb", unwrap_cve_m(e, cast_value(e, xx(e), loc(e), in_(e, "src"), a(e, "argument")))),
                    e.let("st", cve_type(e, e.v("sb"))),
                    e.let("pcv", retag_values(e, e.v("sb"), in_(e, "ptr"))),
                    e.let(
                        "fnv",
                        cv_of(e, code_none(e, loc(e)), e.call(e.eval_builtin("value_empty"), in_(e, "ity"))),
                    ),
                    e.let(
                        "r",
                        unwrap_cve_m(
                            e,
                            const_eval_in(
                                e,
                                xx(e),
                                loc(e),
                                e.stage(
                                    e.mb.labeled(
                                        "c",
                                        e.seq(
                                            e.let("__p", graft(e, e.v("pcv"))),
                                            e.mb.return_to(
                                                "c",
                                                e.if_else(
                                                    e.call(graft(e, e.v("fnv")), tm.ptr_at(e, e.v("__p"), e.n(0))),
                                                    e.call(e.lower(in_(e, "some")), e.v("__p")),
                                                    e.call(e.lower(in_(e, "none")), e.tup()),
                                                ),
                                            ),
                                        ),
                                    )
                                ),
                            ),
                        ),
                    ),
                    e.let(
                        "elem",
                        borrows.lb(
                            e,
                            borrows.lb_acc(e, e.v("st"), "kind"),
                            in_(e, "under"),
                            e.opt_some(ty(e), in_(e, "owned")),
                            e.b(True),
                            borrows.lb_acc(e, e.v("st"), "origin"),
                            borrows.lb_acc(e, e.v("st"), "path"),
                            e.opt_none(int_t(e)),
                            loans=borrows.lb_acc(e, e.v("st"), "loans"),
                        ),
                    ),
                    # the converted argument is consumed: the payload borrow takes its provenance
                    borrows.reservation_end(e, e.v("st")),
                    *call_result(
                        e,
                        retag_values(
                            e,
                            e.v("r"),
                            mk(
                                e,
                                "wi_cref",
                                p("opt", in_(e, "opt")),
                                p("elem", e.v("elem")),
                                # the option's `none` variant, as it is
                                p(
                                    "nonev",
                                    e.call_m(
                                        bim0(
                                            e,
                                            asp_iface(e, "union"),
                                            "variants",
                                            lookup_v(e, xx(e), in_(e, "opt"), asp_iface(e, "union")),
                                        ),
                                        "get",
                                        e.int_of(1),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            p("exception_type", e.option_type_lowered_none()),
        )
    )


def _hook_name(e, name, fail):
    """Host statements binding `name` to the string of the binding hook argument's field `name` (`fields`); its
    errors leave by `fail`."""
    return [
        e.let(name + "_cv", tm.unwrap_or(e, e.call_m(e.v("fields"), "get", e.s(name)), fail)),
        e.let(
            name,
            tm.unwrap_or(
                e,
                as_er(
                    e,
                    hf_rec(e, "h_str", p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v(name + "_cv"))),
                    str_(e),
                ),
                fail,
            ),
        ),
    ]


def module(e):
    x = []
    x.extend(_target_imports(e))
    x.append(e.let("webidl", e.import_local("webidl", "webidl.atz")))
    x.append(e.let("values", e.import_local("values", values.FILE)))
    bind_types(e, x, _target_of(e))
    x.append(
        e.let(
            "t_bytes",
            e.call(e.fld(e.v("target"), "tuple"), e.tup(e.v("t_pu8"), e.v("t_usize"))),
        )
    )
    # The release import's type, lifted (an import's type must be a constant), and the import.
    setup0 = []
    setup0.append(_target_imports(e)[0])
    bind_types(e, setup0, _target_of(e))
    setup0.append(
        e.let(
            "release_t",
            e.call(
                e.fld(e.v("target"), "fn"),
                e.rec(p("params", e.tup(e.v("t_i32"))), p("ret", e.v("t_void"))),
            ),
        )
    )
    setup0.append(e.ret(e.rec(p("release_t", e.v("release_t")))))
    x.append(e.let("k0", e.lower(e.mb.seq(setup0))))
    x.append(e.let("release_t", e.fld(e.v("k0"), "release_t")))
    x.append(
        e.let(
            "release",
            e.call(
                e.fld(e.v("wasm32"), "import_fn"),
                e.rec(
                    p("module", e.s(MODULE)),
                    p("name", e.s("release")),
                    p("ty", e.v("release_t")),
                ),
            ),
        )
    )
    # The release as a dependency (a callable type, so owned handle types are made as plain types).
    x.append(
        e.let(
            "release_dep",
            e.call(
                e.fld(e.v("target"), "func_dep"),
                e.rec(
                    p("name", e.s("webidl_release")),
                    p("params", e.tup(e.s("h"))),
                    p("ty", e.v("release_t")),
                    p("body", e.stage(e.call(e.lower(e.v("release")), e.v("h")))),
                ),
            ),
        )
    )
    x.append(e.let("d", e.define()))
    # The definitions that read the spec table (the hook kinds, `webidl.handle`) are a set of their own: the hooks
    # and handle types a module makes and exports reach only `d`, so an importer never loads the table.
    x.append(e.let("d_ops", e.define()))
    x.append(e.option_type_let())
    def_empty_binding(e, x, "wiebinding", "webidl hook binding")
    mkind_t = e.fld(e.v("webidl"), "mkind_t")
    def_iface(e, x, "wop_m", p("kind", mkind_t), d="d_ops")
    def_obj(e, x, "wop_t", "webidl binding hook", e.rec(p("kind", mkind_t)), d="d_ops")
    # A hook returning a handle: calls the import (rebuilt from its type and name), then adopts the i32 as an owned
    # handle of the returned interface (`adopt`, a `wi_adopt`). A callback hook (`take`) takes its argument, the owned
    # callback (closure.callback_of), by move: the import gets its plain triple and the handle owns the closure.
    def_iface(e, x, "wret_m")
    def_obj(
        e,
        x,
        "wret",
        "webidl owning hook",
        e.rec(p("ity", ty(e)), p("name", str_(e)), p("adopt", ty(e)), p("take", bool_t(e))),
    )
    _raw_type(e, x)
    _adopt_type(e, x)
    _some_type(e, x)
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE_SYS)))
    x.append(e.let("option", e.import_local("option", "option-llvm.atz")))
    # The borrow machinery (lifetimes.atz) under the names borrows.py's builders use: the borrow cast's payload.
    x.append(e.let("lifetimes", e.import_local("lifetimes", lifetimes.FILE_SYS)))
    borrows.bind_exports(e, x, e.v("lifetimes"))
    _handle_fn(e, x)
    _global_hook(e, x)
    _cast_ref_types(e, x)
    self_type(
        e,
        x,
        "wret",
        e.cat(e.s("webidl owning hook "), in_(e, "name")),
        e.aspect_dispatch(asp_id(e, "function"), asp_id(e, "bind")),
        can_cast_from_self(e),
        cast_from_self(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "wret_m"))),
    )
    x.append(e.impl_interface(e.v("wret"), e.mb.eval_aspect_bind(), p("bind", bind_empty(e, "wiebinding"))))
    x.append(e.impl_interface(e.v("wret"), t(e, "wret_m")))
    x.append(
        e.impl_interface(
            e.v("wret"),
            asp_iface(e, "function"),
            p(
                "call",
                body(
                    e,
                    # The caller's context may be a target function body (no builtins), so the string is made here.
                    e.let(
                        "fnv",
                        cv_of(
                            e,
                            code_none(e, loc(e)),
                            e.call(e.eval_builtin("value_empty"), in_(e, "ity")),
                        ),
                    ),
                    *call_result(
                        e,
                        unwrap_cve_m(
                            e,
                            const_eval_in(
                                e,
                                xx(e),
                                loc(e),
                                e.if_else(
                                    in_(e, "take"),
                                    e.mb.as_(
                                        e.stage(
                                            e.mb.labeled(
                                                "c",
                                                e.seq(
                                                    e.let("__o", graft(e, a(e, "argument"))),
                                                    e.mb.return_to(
                                                        "c",
                                                        e.call(
                                                            e.lower(lower_wrap(e, in_(e, "adopt"))),
                                                            e.call(
                                                                graft(e, e.v("fnv")),
                                                                tm.sys_forget(
                                                                    e,
                                                                    e.v("__o"),
                                                                    up(e, e.fld(e.v("destructor"), "forget_key"), 2),
                                                                ),
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            )
                                        ),
                                        e.mb.types_expr(),
                                    ),
                                    e.mb.as_(
                                        e.stage(
                                            e.call(
                                                e.lower(lower_wrap(e, in_(e, "adopt"))),
                                                e.call(graft(e, e.v("fnv")), graft(e, a(e, "argument"))),
                                            )
                                        ),
                                        e.mb.types_expr(),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            p("exception_type", e.option_type_lowered_none()),
        )
    )
    # A hook with a nullable result: calls the import (yielding the option's pair), adopts the payload (`adopt`, a
    # `wi_adopt`: an owned handle, or the scalar as itself) and makes the option through its `of` constructor.
    def_iface(e, x, "wopt_m")
    def_obj(
        e,
        x,
        "wopt",
        "webidl optional hook",
        e.rec(
            p("ity", ty(e)),
            p("name", str_(e)),
            p("oft", e.mb.eval_value()),
            p("adopt", ty(e)),
        ),
    )
    self_type(
        e,
        x,
        "wopt",
        e.cat(e.s("webidl optional hook "), in_(e, "name")),
        e.aspect_dispatch(asp_id(e, "function"), asp_id(e, "bind")),
        can_cast_from_self(e),
        cast_from_self(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "wopt_m"))),
    )
    x.append(e.impl_interface(e.v("wopt"), e.mb.eval_aspect_bind(), p("bind", bind_empty(e, "wiebinding"))))
    x.append(e.impl_interface(e.v("wopt"), t(e, "wopt_m")))
    x.append(
        e.impl_interface(
            e.v("wopt"),
            asp_iface(e, "function"),
            p(
                "call",
                body(
                    e,
                    e.let(
                        "fnv",
                        cv_of(
                            e,
                            code_none(e, loc(e)),
                            e.call(e.eval_builtin("value_empty"), in_(e, "ity")),
                        ),
                    ),
                    *call_result(
                        e,
                        unwrap_cve_m(
                            e,
                            const_eval_in(
                                e,
                                xx(e),
                                loc(e),
                                e.stage(
                                    e.mb.labeled(
                                        "c",
                                        e.seq(
                                            e.let(
                                                "__r",
                                                e.call(
                                                    graft(e, e.v("fnv")),
                                                    graft(e, a(e, "argument")),
                                                ),
                                            ),
                                            e.mb.return_to(
                                                "c",
                                                e.call(
                                                    e.lower(in_(e, "oft")),
                                                    e.tup(
                                                        e.mb.field(e.v("__r"), e.n(0)),
                                                        e.call(
                                                            e.lower(lower_wrap(e, in_(e, "adopt"))),
                                                            e.mb.field(e.v("__r"), e.n(1)),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    )
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            p("exception_type", e.option_type_lowered_none()),
        )
    )
    self_type(
        e,
        x,
        "wop_t",
        e.cat(e.s("webidl "), kind_name(e, in_(e, "kind"), MKINDS)),
        e.aspect_dispatch(lv(e, "wop_m_id"), asp_id(e, "function"), asp_id(e, "bind")),
        can_cast_from_self(e),
        cast_from_self(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.if_only(e.not_(has(e, xx(e), a(e, "other"), "wop_m")), ret_m(e, dfalse(e))),
            e.ret(
                kind_eq(
                    e,
                    in_(e, "kind"),
                    acc(e, xx(e), a(e, "other"), "wop_m", "kind"),
                    MKINDS,
                )
            ),
        ),
    )
    x.append(e.impl_interface(e.v("wop_t"), t(e, "wop_m"), p("kind", in_(e, "kind"))))
    x.append(
        e.impl_interface(
            e.v("wop_t"),
            e.mb.eval_aspect_bind(),
            p("bind", bind_empty(e, "wiebinding")),
        )
    )

    fn_def(
        e,
        x,
        "webidl",
        "h_str",
        e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("cv", cve_t(e))),
        str_(e),
    )
    fn_fails(e, "h_str")
    fn_impl(
        e,
        x,
        "h_str",
        body(
            e,
            e.let(
                "c",
                must_ok(e, const_eval_in(e, xx(e), loc(e), e.stage(graft(e, a(e, "cv"))))),
            ),
            e.let(
                "sk",
                lookup(e, xx(e), cve_type(e, e.v("c")), e.mb.eval_aspect_string_const()),
            ),
            e.if_only(
                e.not_(e.fld(e.v("sk"), "is_some")),
                fail_err(e, loc(e), "webidl: iface and member must be strings"),
            ),
            e.ret(
                bim(
                    e,
                    e.mb.eval_aspect_string_const(),
                    "get",
                    e.fld(e.v("sk"), "value"),
                    cve_value(e, e.v("c")),
                )
            ),
        ),
    )

    x.append(
        e.impl_interface(
            e.v("wop_t"),
            asp_iface(e, "function"),
            p(
                "call",
                body(
                    e,
                    e.let("kind", in_(e, "kind")),
                    e.let("argv", a(e, "argument")),
                    e.if_only(
                        e.not_(cve_has(e, e.v("argv"))),
                        ret_m(e, err_cve(e, loc(e), "webidl: hook argument has no value")),
                    ),
                    e.let(
                        "rk",
                        lookup(e, xx(e), cve_type(e, e.v("argv")), asp_iface(e, "record")),
                    ),
                    e.if_only(
                        e.not_(e.fld(e.v("rk"), "is_some")),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                "webidl: hook argument must be {iface, member}",
                            ),
                        ),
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
                    # the interface and the member are both read before any failure leaves: the errors of both
                    # are the call's
                    tm.gather_let(e, "__wpc"),
                    tm.part_opt(e, "__wpc", "iface", str_(e), lambda fail: _hook_name(e, "iface", fail)),
                    e.let("mcell", e.rec(p("v", e.dstr("constructor")))),
                    e.if_only(
                        e.not_(_kind_is(e, "ctor", "cast", "cast_ref")),
                        e.mb.labeled(
                            "__wpm",
                            e.seq(
                                *_hook_name(e, "member", tm.fail_collect(e, "__wpc", e.mb.return_label("__wpm"))),
                                e.mb.set(e.fld(e.v("mcell"), "v"), e.v("member")),
                            ),
                        ),
                    ),
                    tm.fail_gathered(e, "__wpc", tm.fail_ret(e)),
                    tm.part_value(e, "iface"),
                    e.let("member", e.fld(e.v("mcell"), "v")),
                    e.if_only(
                        _kind_is(e, "const"),
                        e.seq(
                            e.let(
                                "value",
                                e.call(
                                    _webidl(e, "const_value"),
                                    e.rec(
                                        p(
                                            "table",
                                            e.lower(e.fld(e.v("webidl"), "spec")),
                                        ),
                                        p("iface", e.v("iface")),
                                        p("member", e.v("member")),
                                    ),
                                ),
                            ),
                            ret_m(
                                e,
                                ok_cve(
                                    e,
                                    unwrap_cve_m(
                                        e,
                                        const_eval_in(
                                            e,
                                            xx(e),
                                            loc(e),
                                            e.stage(e.lower(e.call_m(e.v("value"), "trunc", int_t(e)))),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.let(
                        "sig",
                        e.call(
                            _webidl(e, "sig"),
                            e.rec(
                                p("table", e.lower(e.fld(e.v("webidl"), "spec"))),
                                p("iface", e.v("iface")),
                                # a callback's member is the event type of a listener for one ("": any event)
                                p(
                                    "member",
                                    e.if_else(
                                        or_b(
                                            e,
                                            _kind_is(e, "cast", "cast_ref"),
                                            and_b(e, _kind_is(e, "callback"), e.eq(e.v("member"), e.s(""))),
                                        ),
                                        e.opt_none(str_(e)),
                                        e.opt_some(str_(e), e.v("member")),
                                    ),
                                ),
                                p("kind", e.v("kind")),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.not_(e.call_m(e.v("sig"), "ok", e.tup())),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                e.cat(
                                    e.s("webidl: "),
                                    e.call_m(e.v("sig"), "err", e.tup()),
                                ),
                            ),
                        ),
                    ),
                    # The parameter types: handles as the raw handle type of their interface, the rest by kind.
                    e.let("params", e.list_new(ty(e))),
                    e.if_only(
                        e.call_m(e.v("sig"), "self", e.tup()),
                        push(
                            e,
                            e.v("params"),
                            _raw_of(
                                e,
                                e.opt_some(str_(e), e.call_m(e.v("sig"), "iface", e.tup())),
                            ),
                        ),
                    ),
                    # A callback hook's one parameter: the owned callback's `(call, object, destroy)` triple
                    # (closure.callback_of, taken by move),
                    # the call's function type derived from the callback's signature: the object pointer, then its
                    # arguments (a handle or a string as a new owned handle of its interface, an optional or nullable
                    # one as an option of it) as one parameter (a tuple of them when several), and its scalar result.
                    e.if_only(
                        _kind_is(e, "callback"),
                        e.seq(
                            e.let("cparams", e.list_new(ty(e))),
                            # the arguments (the first buffer one) and the result are checked before any failure
                            # leaves: the errors of both are the hook's
                            tm.gather_let(e, "__cbc"),
                            e.mb.labeled(
                                "__cba",
                                e.seq(
                                    e.foreach(
                                        e.call_m(e.v("sig"), "cb_args", e.tup()),
                                        "cp",
                                        e.seq(
                                            e.if_only(
                                                variant_is(
                                                    e,
                                                    e.call_m(e.v("cp"), "kind", e.tup()),
                                                    "buf",
                                                ),
                                                tm.fail_collect(e, "__cbc", e.mb.return_label("__cba"))(
                                                    e.cat(
                                                        e.s("webidl: buffer callback arguments are not supported: "),
                                                        e.v("iface"),
                                                    )
                                                ),
                                            ),
                                            _opt_param(
                                                e,
                                                e.v("cparams"),
                                                e.v("cp"),
                                                e.if_else(
                                                    variant_is(
                                                        e,
                                                        e.call_m(e.v("cp"), "kind", e.tup()),
                                                        "handle",
                                                        "str",
                                                    ),
                                                    e.fld(
                                                        _handle_types(
                                                            e,
                                                            e.call_m(e.v("cp"), "iface", e.tup()),
                                                        ),
                                                        "type",
                                                    ),
                                                    _kind_type(
                                                        e,
                                                        e.call_m(e.v("cp"), "kind", e.tup()),
                                                        WPARAM_TYPES,
                                                        "parameter",
                                                    ),
                                                ),
                                                tm.fail_collect(e, "__cbc", e.mb.return_label("__cba")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            e.let("crk", e.call_m(e.v("sig"), "cb_ret", e.tup())),
                            e.if_only(
                                variant_is(e, e.v("crk"), "handle", "str", "buf"),
                                tm.fail_collect(e, "__cbc", e.seq())(
                                    e.cat(
                                        e.s("webidl: callback result of kind "),
                                        kind_name(e, e.v("crk"), TKINDS),
                                        e.s(" is not supported: "),
                                        e.v("iface"),
                                    )
                                ),
                            ),
                            tm.fail_gathered(e, "__cbc", tm.fail_ret(e)),
                            e.let("cret", _kind_type(e, e.v("crk"), WRET_TYPES, "result")),
                            count_let(e, "ncp"),
                            count_loop(e, "ncp", e.v("cparams")),
                            e.let("fparams", e.list_new(ty(e), e.lower_v("t_pv"))),
                            e.if_only(
                                e.eq(e.fld(e.v("ncp"), "v"), e.int_of(1)),
                                push(
                                    e,
                                    e.v("fparams"),
                                    e.call_m(e.v("cparams"), "get", e.int_of(0)),
                                ),
                            ),
                            e.if_only(
                                e.mb.operator_gt(e.fld(e.v("ncp"), "v"), e.int_of(1)),
                                push(
                                    e,
                                    e.v("fparams"),
                                    e.call(
                                        e.lower(e.fld(e.v("target"), "h_tuple")),
                                        e.v("cparams"),
                                    ),
                                ),
                            ),
                            e.let(
                                "callt",
                                e.call(
                                    e.lower(e.fld(e.v("target"), "h_fn")),
                                    e.rec(
                                        p("params", e.v("fparams")),
                                        p("ret", e.v("cret")),
                                    ),
                                ),
                            ),
                            # the boundary's three i32s (webidl.atz's `CALLBACK_BOUNDARY`) typed: the call's function
                            # reference, the object pointer and the destroy's function reference
                            push(
                                e,
                                e.v("params"),
                                e.call(
                                    e.lower(e.fld(e.v("target"), "h_tuple")),
                                    e.list_new(ty(e), *_callback_triple(e, e.v("callt"))),
                                ),
                            ),
                        ),
                    ),
                    # every argument's parameter type is made before any failure leaves: the errors of all of them
                    # are the hook's
                    tm.gather_let(e, "__oac"),
                    e.if_only(
                        e.not_(_kind_is(e, "callback")),
                        e.foreach(
                            e.call_m(e.v("sig"), "args", e.tup()),
                            "ap",
                            e.seq(
                                e.let("ak", e.call_m(e.v("ap"), "kind", e.tup())),
                                e.let("abytes", variant_is(e, e.v("ak"), "str", "buf")),
                                e.let(
                                    "absent_able",
                                    or_b(
                                        e,
                                        e.call_m(e.v("ap"), "optional", e.tup()),
                                        e.call_m(e.v("ap"), "nullable", e.tup()),
                                    ),
                                ),
                                # a required string or buffer is its two parameters; any other argument is one
                                e.if_else(
                                    and_b(e, e.v("abytes"), e.not_(e.v("absent_able"))),
                                    e.seq(
                                        push(e, e.v("params"), e.lower_v("t_pu8")),
                                        push(e, e.v("params"), e.lower_v("t_usize")),
                                    ),
                                    e.mb.labeled(
                                        "__oal",
                                        e.seq(
                                            _opt_param(
                                                e,
                                                e.v("params"),
                                                e.v("ap"),
                                                e.if_else(
                                                    e.v("abytes"),
                                                    e.mb.as_(e.lower_v("t_bytes"), ty(e)),
                                                    e.if_else(
                                                        variant_is(e, e.v("ak"), "handle"),
                                                        # a borrow cast's import takes the handle its argument's
                                                        # place holds as the i32 it is (wcref)
                                                        e.if_else(
                                                            _kind_is(e, "cast_ref"),
                                                            e.mb.as_(e.lower_v("t_i32"), ty(e)),
                                                            _raw_of(
                                                                e,
                                                                e.call_m(e.v("ap"), "iface", e.tup()),
                                                            ),
                                                        ),
                                                        _kind_type(
                                                            e,
                                                            e.v("ak"),
                                                            WPARAM_TYPES,
                                                            "parameter",
                                                        ),
                                                    ),
                                                ),
                                                tm.fail_collect(e, "__oac", e.mb.return_label("__oal")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    tm.fail_gathered(e, "__oac", tm.fail_ret(e)),
                    e.let("ret_out", e.call_m(e.v("sig"), "ret_out", e.tup())),
                    e.let("rkind", e.call_m(e.v("sig"), "ret_kind", e.tup())),
                    e.let("rhandle", variant_is(e, e.v("rkind"), "handle", "str")),
                    e.let(
                        "rty",
                        e.if_else(
                            e.v("ret_out"),
                            e.call(
                                e.lower(e.fld(e.v("target"), "h_tuple")),
                                e.list_new(
                                    ty(e),
                                    e.mb.as_(e.lower_v("t_i32"), ty(e)),
                                    _kind_type(e, e.v("rkind"), WRET_TYPES, "result"),
                                ),
                            ),
                            _kind_type(e, e.v("rkind"), WRET_TYPES, "result"),
                        ),
                    ),
                    e.let(
                        "fnty",
                        e.call(
                            e.lower(e.fld(e.v("target"), "h_fn")),
                            e.rec(p("params", e.v("params")), p("ret", e.v("rty"))),
                        ),
                    ),
                    e.let(
                        "name",
                        e.call(
                            _webidl(e, "mangle"),
                            e.rec(
                                p("iface", e.call_m(e.v("sig"), "iface", e.tup())),
                                p("member", e.call_m(e.v("sig"), "member", e.tup())),
                                p("kind", e.v("kind")),
                            ),
                        ),
                    ),
                    e.let(
                        "ity",
                        e.call(
                            e.lower(e.fld(e.v("wasm32"), "h_import_t")),
                            e.rec(
                                p("module", e.s(MODULE)),
                                p("name", e.v("name")),
                                p("ty", e.v("fnty")),
                            ),
                        ),
                    ),
                    # A borrow cast: the `wcref` over the import, with the types its calls need (made here, where
                    # the spec table is read).
                    e.if_only(
                        _kind_is(e, "cast_ref"),
                        e.seq(
                            e.let("crt", _handle_types(e, e.opt_some(str_(e), e.v("iface")))),
                            e.let("cra", _handle_types(e, e.opt_none(str_(e)))),
                            e.let("crraw", _raw_of(e, e.opt_none(str_(e)))),
                            e.let("crp", borrows.ref_type(e, e.v("crraw"), borrows.bk(e, False))),
                            e.let("cro", _opt_types(e, e.v("crp"), tm.fail_ret(e))),
                            ret_m(
                                e,
                                ok_cve(
                                    e,
                                    cv_of(
                                        e,
                                        code_none(e, loc(e)),
                                        e.call(
                                            e.eval_builtin("value_object_const"),
                                            e.rec(
                                                p(
                                                    "type",
                                                    mk(
                                                        e,
                                                        "wcref",
                                                        p("ity", e.v("ity")),
                                                        p("name", e.v("name")),
                                                        p("src", e.fld(e.v("cra"), "ref")),
                                                        p("ptr", e.v("crp")),
                                                        p("opt", e.fld(e.v("cro"), "type")),
                                                        p("some", e.fld(e.v("cro"), "some")),
                                                        p("none", e.fld(e.v("cro"), "none")),
                                                        p("under", _raw_of(e, e.opt_some(str_(e), e.v("iface")))),
                                                        p("owned", e.fld(e.v("crt"), "type")),
                                                    ),
                                                ),
                                                # The import's name: the data a lifted hook exports (as a string).
                                                p("data", e.v("name")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.v("ret_out"),
                        e.seq(
                            e.let(
                                "rhts",
                                e.if_else(
                                    e.v("rhandle"),
                                    _handle_types(e, e.call_m(e.v("sig"), "ret_iface", e.tup())),
                                    e.rec(
                                        p(
                                            "type",
                                            _kind_type(e, e.v("rkind"), WRET_TYPES, "result"),
                                        ),
                                        p(
                                            "own",
                                            _kind_type(e, e.v("rkind"), WRET_TYPES, "result"),
                                        ),
                                        *[
                                            p(
                                                kname,
                                                e.call(
                                                    e.lower(e.fld(e.v("destructor"), kname)),
                                                    e.rec(
                                                        p("xx", xx(e)),
                                                        p("loc", loc(e)),
                                                        p(
                                                            "type",
                                                            _kind_type(
                                                                e,
                                                                e.v("rkind"),
                                                                WRET_TYPES,
                                                                "result",
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            )
                                            for kname in ["ref", "mut"]
                                        ],
                                    ),
                                ),
                            ),
                            e.let(
                                "radopt",
                                e.if_else(
                                    e.v("rhandle"),
                                    _handle_adopter(e, e.call_m(e.v("sig"), "ret_iface", e.tup())),
                                    _adopter(
                                        e,
                                        e.fld(e.v("rhts"), "type"),
                                        e.fld(e.v("rhts"), "type"),
                                        e.fld(e.v("rhts"), "type"),
                                    ),
                                ),
                            ),
                            e.let(
                                "optr",
                                unwrap_m(
                                    e,
                                    e.call(
                                        e.lower(e.fld(e.v("option"), "types")),
                                        e.rec(
                                            p("xx", xx(e)),
                                            p("loc", loc(e)),
                                            p("elem", e.fld(e.v("rhts"), "type")),
                                        ),
                                    ),
                                    cve_t(e),
                                ),
                            ),
                            ret_m(
                                e,
                                ok_cve(
                                    e,
                                    cv_of(
                                        e,
                                        code_none(e, loc(e)),
                                        e.call(
                                            e.eval_builtin("value_object_const"),
                                            e.rec(
                                                p(
                                                    "type",
                                                    mk(
                                                        e,
                                                        "wopt",
                                                        p("ity", e.v("ity")),
                                                        p("name", e.v("name")),
                                                        p(
                                                            "oft",
                                                            e.fld(e.v("optr"), "of"),
                                                        ),
                                                        p("adopt", e.v("radopt")),
                                                    ),
                                                ),
                                                p("data", e.v("name")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.v("rhandle"),
                        ret_m(
                            e,
                            ok_cve(
                                e,
                                cv_of(
                                    e,
                                    code_none(e, loc(e)),
                                    e.call(
                                        e.eval_builtin("value_object_const"),
                                        e.rec(
                                            p(
                                                "type",
                                                mk(
                                                    e,
                                                    "wret",
                                                    p("ity", e.v("ity")),
                                                    p("name", e.v("name")),
                                                    p("take", _kind_is(e, "callback")),
                                                    p(
                                                        "adopt",
                                                        _handle_adopter(e, e.call_m(e.v("sig"), "ret_iface", e.tup())),
                                                    ),
                                                ),
                                            ),
                                            # The import's name: the data a lifted hook exports (as a string).
                                            p("data", e.v("name")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                code_none(e, loc(e)),
                                e.call(e.eval_builtin("value_empty"), e.v("ity")),
                            ),
                        )
                    ),
                ),
            ),
            p("exception_type", e.option_type_lowered_none()),
        )
    )
    x.append(e.finish(e.v("d")))
    x.append(e.finish(e.v("d_ops")))
    defs = []
    defs.append(p("wop_t_new", e.fld(e.v("wop_t"), "new")))
    defs.append(p("handle", e.fld(e.v("handle_b"), "func")))
    defs.append(p("handle_any", e.fld(e.v("handle_any_b"), "func")))
    defs.append(p("global_hook", e.fld(e.v("global_hook_b"), "func")))
    defs.append(p("t_i32", e.v("t_i32")))
    defs.append(p("bytes_t", e.v("t_bytes")))
    defs.append(p("release_t", e.v("release_t")))
    x.append(e.ret(e.rec(*defs)))

    # The type objects and hooks are made at the stage above: lowered, their constructors (callable types) are the
    # functions this host-facing level calls (`lty`, `mk_arg`); at one level a constructor is a type, not callable.
    top = []
    top.extend(_target_imports(e))
    top.append(e.let("webidl", e.import_local("webidl", "webidl.atz")))
    top.append(e.let("k", e.lower(e.mb.seq(x))))
    exports = []
    exports.append(p("module", e.s(MODULE)))
    top.append(e.let("gfn_d", e.define()))
    # The hook kinds as const functions: each calls its kind object's function aspect with the caller's argument.
    for kind in HOOK_KINDS:
        top.append(
            e.let(
                kind + "_o",
                e.call(
                    e.fld(e.v("k"), "wop_t_new"),
                    e.rec(p("kind", e.call(e.fld(e.v("webidl"), "mk_" + kind), e.tup()))),
                ),
            )
        )
        const_fn(
            e,
            top,
            kind + "_b",
            "webidl." + kind,
            bim(
                e,
                asp_iface(e, "function"),
                "call",
                e.lower(e.v(kind + "_o")),
                e.rec(
                    p("xx", xx(e)),
                    p("loc", loc(e)),
                    p(
                        "function",
                        cv_of(
                            e,
                            code_none(e, loc(e)),
                            e.call(e.eval_builtin("value_empty"), e.lower(e.v(kind + "_o"))),
                        ),
                    ),
                    p("argument", a(e, "argument")),
                ),
            ),
            d="gfn_d",
        )
        exports.append(p(kind, e.fld(e.v(kind + "_b"), "func")))
    exports.append(p("handle", e.fld(e.v("k"), "handle")))
    exports.append(p("handle_any", e.fld(e.v("k"), "handle_any")))
    exports.append(p("bytes_t", e.fld(e.v("k"), "bytes_t")))
    # `global` is a set of its own: code that calls it (in a function body) reaches only it, not the hook kinds
    # (whose definitions reach the spec table).
    top.append(e.let("gfn_global", e.define()))
    for special in [GLOBAL]:
        top.append(e.let(special + "_o", e.fld(e.call(e.fld(e.v("k"), "global_hook"), e.tup()), "hook")))
        const_fn(
            e,
            top,
            special + "_b",
            "webidl." + special,
            bim(
                e,
                asp_iface(e, "function"),
                "call",
                e.lower(e.v(special + "_o")),
                e.rec(
                    p("xx", xx(e)),
                    p("loc", loc(e)),
                    p(
                        "function",
                        cv_of(
                            e,
                            code_none(e, loc(e)),
                            e.call(
                                e.eval_builtin("value_empty"),
                                e.lower(e.v(special + "_o")),
                            ),
                        ),
                    ),
                    p("argument", a(e, "argument")),
                ),
            ),
            d="gfn_global",
        )
        exports.append(p(special, e.fld(e.v(special + "_b"), "func")))
    top.append(e.finish(e.v("gfn_d")))
    top.append(e.finish(e.v("gfn_global")))
    top.append(e.ret(e.rec(*exports)))
    return top
