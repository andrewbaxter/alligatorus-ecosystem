"""The compiler's reference aspect (`eval.aspect_reference`) as the in-language targets implement it
(docs/borrows-per-target-2026-11-20.md).

reference-test-lib.atz (target-blind): const functions over any argument whose type answers the aspect, calling it
as the borrow library will: `shared_read(x)` makes a shared reference to the place `x`, keeps it (`materialize`) and
reads it; `keep_mut(x)` the same with a mutable reference (the pointer model keeps every reference; the value model
keeps a mutable reference to an object and refuses one to a slot value); `assign_through(x)` makes a mutable
reference, writes the constant 7 through it while it is still the place and reads the place back.

reference-test.atz (llvm, Linux) / reference-test-wasm.atz (wat, WASI): a test app (apps.AppTest) exiting with the
count of failed checks: the shared read of an i32 binding is its value; the assignment through a reference lands in the binding; a
kept mutable reference to a pointer reaches the pointee (a store through `keep_mut(p).at(0)` is seen through `p`);
on llvm a kept mutable reference to the i32 binding is the binding itself (`keep_mut(x) = 9` lands).
reference-test-wasm-err.atz: on the wat target a kept mutable reference to an i32 binding is refused (build_fail).
"""

from .. import apps
from .. import target_mb as tm
from ..apps import AppTest
from ..target_mb import a, bim, const_fn, cve_type, cve_value, cv_of, err_cve, loc, lookup, ok_cve, xx, body

LIB = "lib"
LLVM = "llvm"
WASM = "wasm"
WASM_ERR = "wasm_err"
FUNCS = ["shared_read", "keep_mut", "assign_through"]


def _lo(e, name):
    return e.lower(e.v(name))


def _ref(e, method, *fields):
    """The reference aspect `asp`'s `method` on `{xx, loc, fields...}`."""
    return bim(
        e,
        e.mb.eval_aspect_reference(),
        method,
        e.v("asp"),
        e.rec(e.p("xx", xx(e)), e.p("loc", loc(e)), *fields),
    )


def _unwrap(e, res):
    return tm.unwrap_cve_m(e, res)


def _const_7(e):
    """The constant int 7 as a code value (the write converts it to the place's type)."""
    return _unwrap(e, tm.const_eval_in(e, xx(e), loc(e), e.stage(e.lower(e.mb.as_(e.n(7), e.mb.types_int())))))


def _fn(e, top, name, *stmts):
    """A const function `name` over `arg.argument` with the aspect of its type bound as `asp`, running `stmts`."""
    const_fn(
        e,
        top,
        name + "_b",
        "reference-test." + name,
        body(
            e,
            e.let("argv", a(e, "argument")),
            e.if_only(
                e.not_(tm.cve_has(e, e.v("argv"))),
                tm.ret_m(e, err_cve(e, loc(e), "reference-test." + name + ": argument has no value")),
            ),
            e.let("ak", lookup(e, xx(e), cve_type(e, e.v("argv")), e.mb.eval_aspect_reference())),
            e.if_only(
                e.not_(e.fld(e.v("ak"), "is_some")),
                tm.ret_m(
                    e,
                    err_cve(
                        e,
                        loc(e),
                        e.cat(
                            e.s("reference-test." + name + ": "),
                            tm.ty_desc(e, cve_type(e, e.v("argv"))),
                            e.s(" has no reference aspect"),
                        ),
                    ),
                ),
            ),
            e.let("asp", e.fld(e.v("ak"), "value")),
            *stmts,
        ),
    )


def _read_kept(e, kind):
    """Statements making a reference of `kind` to the argument, keeping it and returning the read of the kept one."""
    return [
        e.let("r", _unwrap(e, _ref(e, "make", e.p("cv", e.v("argv")), e.p("kind", kind)))),
        e.let("m", _unwrap(e, _ref(e, "materialize", e.p("cv", e.v("r")), e.p("kind", kind)))),
        e.ret(_ref(e, "read", e.p("cv", e.v("m")))),
    ]


def _lib(e):
    top = [e.let("d", e.define())]
    _fn(e, top, "shared_read", *_read_kept(e, e.mb.eval_reference_kind_ref()))
    _fn(e, top, "keep_mut", *_read_kept(e, e.mb.eval_reference_kind_mut()))
    _fn(
        e,
        top,
        "assign_through",
        e.let("r", _unwrap(e, _ref(e, "make", e.p("cv", e.v("argv")), e.p("kind", e.mb.eval_reference_kind_mut())))),
        e.let("v", _const_7(e)),
        e.let("code", tm.unwrap_m(e, _ref(e, "write", e.p("cv", e.v("r")), e.p("value", e.v("v"))), e.mb.types_cve())),
        e.let("after", _unwrap(e, _ref(e, "read", e.p("cv", e.v("r"))))),
        e.ret(ok_cve(e, cv_of(e, e.v("code"), cve_value(e, e.v("after"))))),
    )
    top.append(e.finish(e.v("d")))
    top.append(e.ret(e.rec(*[e.p(f, e.fld(e.v(f + "_b"), "func")) for f in FUNCS])))
    return top


def _checks(e, kind, check):
    """The program's statements over `check` (apps.AppTest: a failed check counted)."""
    lib = e.v("lib")
    shared_read, keep_mut, assign_through = [e.lower(e.fld(lib, f)) for f in FUNCS]
    lo = lambda n: e.lower(e.v(n))  # noqa: E731
    out = [
        e.let("x", e.mb.as_(e.n(5), lo("t_i32"))),
        check(e.eq(e.call(shared_read, e.v("x")), e.n(5))),
        e.let("a1", e.call(assign_through, e.v("x"))),
        check(e.eq(e.v("x"), e.n(7))),
        check(e.eq(e.v("a1"), e.n(7))),
    ]
    if kind == WASM_ERR:
        # a kept mutable reference to a slot value: the value model refuses it
        out.append(e.let("k", e.call(keep_mut, e.v("x"))))
    if kind == LLVM:
        # the pointer model keeps every reference: the kept one is the binding itself
        out.append(e.mb.set(e.call(keep_mut, e.v("x")), e.n(9)))
        out.append(check(e.eq(e.v("x"), e.n(9))))
    # a kept mutable reference to a pointer reaches the pointee
    out += [
        e.let("p", tm.conv(e, lo("ptr_cast"), e.call(lo("key"), e.tup()), lo("t_pi32"))),
        e.mb.set(tm.ptr_at(e, e.v("p"), e.n(0)), e.n(3)),
        e.mb.set(tm.ptr_at(e, e.call(keep_mut, e.v("p")), e.n(0)), e.n(11)),
        check(e.eq(tm.ptr_at(e, e.v("p"), e.n(0)), e.n(11))),
    ]
    return out


def module(e, kind):
    if kind == LIB:
        return _lib(e)
    app = AppTest(e, apps.LLVM if kind == LLVM else apps.WASM)
    app.let("lib", e.import_local("lib", "reference-test-lib.atz"))
    app.ptr("t_pi32", "t_i32")
    app.let("ptr_cast", e.fld(app.lib_v(), "ptr_cast"))
    # A memory block to point into: the module's SipHash key block (an alloc dependency of its own).
    app.let("key", e.call_m(e.v(app.mod), "siphash_key", e.tup()))
    check = app.lower()
    return app.finish(_checks(e, kind, check))
