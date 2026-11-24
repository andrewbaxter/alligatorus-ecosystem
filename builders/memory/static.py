"""static-llvm.atz: one value of any `sync` type in a global slot, for state threads share without a handle passed to
every task: the opt-in, checked form of a global (llvm's `alloc_dep` is the raw one, the sys layer's).

`static.type(elem)` yields `{type, at, init, take}` for a constant element type `elem`, which must pass values.atz's
`detach` walk (the slot is no function's: no borrow, no lifetime level, no loan), its `sync` walk (readers on several
threads reach it at once: an atomic shared pointer, a mutex of a sendable element, a number; a raw pointer or a
non-atomic shared value is refused) and its `send` walk (`init` and `take` move the element between the threads that
call them). Each call makes one slot (a zeroed global of the element type) and its initialized flag:
- `init(x)` moves `x` into the slot, once, on one thread before the threads that read it start (a second `init`
  traps; the flag is plain memory, ordered against the readers by their threads' start);
- `at()` is the slot's handle (`type`: an unowned, copyable value, `send` and `sync`; as every box handle it is made
  from a pointer, so a raw `llvm.ptr` cast to it is the sys-level forgery a raw pointer always is) whose `get()` is the
  element's shared in-place use (values.atz's element aspect, as a shared owner's) on any thread; `at` before `init`
  traps (the slot holds no element yet), and a handle taken before `take` is the app's to stop using;
- `take()` moves the element out (the slot zeroed and uninitialized again: a later `init` may refill it): what an
  app does at its end so the element drops (the heap check counts what a static keeps).
The slot's functions (`static_<elem>_elem`, `_init`, `_take`, `_at`) are dependencies defined once per slot.
"""

from .. import target_mb as tm
from . import destructor
from .box import _handle, _raw_of, SHARE
from ..core import values
from ..eco_mb import p
from ..target_mb import (
    a,
    bind_value_aspects,
    body,
    const_fn,
    const_type_arg,
    conv,
    cve_has,
    cve_t,
    err_cve,
    fn_type_of,
    func_dep,
    ident_of,
    loc,
    ret_m,
    ty,
    ty_desc,
    up,
    xx,
)
from .destructor import floor_join, floor_none

FILE = "static-llvm.atz"
# the dependency bodies are staged in the const function's host body (as in box.py)
BODY_MOD = 2
BODY_HOST = 1


def module(e):
    label = "static.type"
    tg = tm.TargetLlvm()
    x = []
    tg.imports(e, x)
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE_SYS)))
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("lifetimes", e.import_local("lifetimes", "lifetimes-sys.atz")))
    bind_value_aspects(e, x)
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    for name in ["i32", "u8", "void"]:
        x.append(e.let(name, e.fld(e.v("lib"), name)))
    for name, to in [("pv", "void"), ("pi32", "i32"), ("pu8", "u8")]:
        x.append(e.let(name, e.call(e.fld(e.v("lib"), "ptr"), e.v(to))))
    for name in ["ptr_cast", "ptr_to_int"]:
        x.append(e.let(name, e.fld(e.v("lib"), name)))
    _handle(e, x, "st", "static", SHARE, threads=True)

    def h1(name):
        return e.lower(e.v(name))

    def m2(name):
        return up(e, e.v(name), BODY_MOD)

    def lib2(lib, name):
        return up(e, e.fld(e.v(lib), name), BODY_MOD)

    def dep(suffix, params, param_types, ret, body_):
        return func_dep(
            e,
            e.lower(e.fld(e.v("lib"), "h_func_dep")),
            e.cat(e.v("name"), e.s(suffix)),
            params,
            fn_type_of(e, e.lower(e.v("lib")), param_types, ret),
            body_,
        )

    def slot_addr():
        """The slot's address (a `pv`), in a body."""
        return conv(e, lib2("lib", "ptr_cast"), e.call(h1("slot"), e.tup()), m2("pv"))

    def flag():
        """The initialized flag's place, in a body."""
        return tm.ptr_at(e, e.call(h1("flag_dep"), e.tup()), e.n(0))

    def place():
        """The element's place in the slot, in a body."""
        return tm.ptr_at(e, conv(e, lib2("lib", "ptr_cast"), slot_addr(), h1("pelem")), e.n(0))

    def trap():
        return e.call(lib2("lib", "trap"), e.tup())

    parts = [
        e.let("argv", a(e, "argument")),
        e.if_only(e.not_(cve_has(e, e.v("argv"))), ret_m(e, err_cve(e, loc(e), label + ": argument has no value"))),
        *const_type_arg(e, label, e.v("argv"), "elem"),
        # the slot is no function's (`detach`), readers on several threads reach it (`sync`), `init` and `take` move
        # the element between threads (`send`)
        *[
            tm.unwrap_or(
                e,
                e.call(
                    e.lower(e.fld(e.v("values"), check)),
                    e.rec(p("xx", xx(e)), p("loc", loc(e)), p("type", e.v("elem"))),
                ),
                tm.fail_ret(e),
            )
            for check in ["detach_check", "sync_check", "send_check"]
        ],
        e.let("floor", floor_join(e, floor_none(e), e.v("elem"), cve_t(e))),
        e.if_only(
            e.fld(e.v("floor"), "is_some"),
            ret_m(
                e,
                err_cve(
                    e,
                    loc(e),
                    e.cat(
                        e.s(label + ": "),
                        ty_desc(e, e.v("elem")),
                        e.s(" holds a lifetime level: a static is no function's"),
                    ),
                ),
            ),
        ),
        *[e.let(name, e.lower(e.v(name))) for name in ["pv", "pi32", "void", "i32", "ptr_cast", "ptr_to_int"]],
        e.let("name", e.cat(e.s("static_"), ident_of(e, ty_desc(e, e.v("elem"))))),
        e.let("pelem", e.call(e.lower(e.fld(e.v("lib"), "h_ptr")), e.v("elem"))),
        e.let(
            "m_elem",
            dep(
                "_elem",
                ("b",),
                [e.v("pv")],
                e.v("pelem"),
                e.stage(
                    e.seq(e.ret(conv(e, up(e, e.v("ptr_cast"), BODY_HOST), e.v("b"), up(e, e.v("pelem"), BODY_HOST))))
                ),
            ),
        ),
        # the slot (a zeroed global of the element type) and its flag
        e.let(
            "slot",
            e.call(
                e.lower(e.fld(e.v("lib"), "h_alloc_dep")),
                e.rec(p("name", e.cat(e.v("name"), e.s("_slot"))), p("ty", e.v("elem"))),
            ),
        ),
        e.let(
            "flag_dep",
            e.call(
                e.lower(e.fld(e.v("lib"), "h_alloc_dep")),
                e.rec(p("name", e.cat(e.v("name"), e.s("_flag"))), p("ty", e.v("i32"))),
            ),
        ),
        e.let("handle_t", _raw_of(e, "st")),
        e.let(
            "at_dep",
            dep(
                "_at",
                (),
                [],
                e.v("handle_t"),
                e.stage(e.seq(e.if_only(e.eq(flag(), e.n(0)), trap()), e.ret(e.mb.as_(slot_addr(), h1("handle_t"))))),
            ),
        ),
        e.let(
            "init_dep",
            dep(
                "_init",
                ("x",),
                [e.v("elem")],
                e.v("void"),
                e.stage(
                    e.seq(
                        e.if_only(e.not_(e.eq(flag(), e.n(0))), trap()),
                        e.mb.set(flag(), e.mb.as_(e.n(1), m2("i32"))),
                        e.call(lib2("values", "elem_put"), e.tup(place(), e.v("x"))),
                    )
                ),
            ),
        ),
        e.let(
            "take_dep",
            dep(
                "_take",
                (),
                [],
                e.v("elem"),
                e.stage(
                    e.seq(
                        e.if_only(e.eq(flag(), e.n(0)), trap()),
                        e.mb.set(flag(), e.mb.as_(e.n(0), m2("i32"))),
                        e.ret(e.call(lib2("values", "elem_take"), place())),
                    )
                ),
            ),
        ),
        tm.const_result(
            e, ("type", e.v("handle_t")), ("at", e.v("at_dep")), ("init", e.v("init_dep")), ("take", e.v("take_dep"))
        ),
    ]
    const_fn(
        e,
        x,
        "static_b",
        label,
        body(e, *parts),
        result=("rec", [("type", "type"), ("at", "wrapper"), ("init", "wrapper"), ("take", "wrapper")]),
        arg="type",
    )
    x.append(e.finish(e.v("d")))
    x.append(e.ret(e.rec(p("type", e.fld(e.v("static_b"), "func")))))
    return x
