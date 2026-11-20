"""js-reference-test.atz: the compiler's reference aspect on the js target (the value model,
docs/borrows-per-target-2026-11-20.md), through reference-test-lib.atz's const functions (builders/core/reference_test.py):
the shared read of a number binding is its value (`shared 5`); the assignment through a mutable reference lands in the
binding (`assign 7`); a kept mutable reference to an object is the object, a field written through it is seen through
the binding (`field 11`). js-fail-reference.atz: a kept mutable reference to a number binding is refused (build_fail).
"""

from .. import target_mb as tm
from .js_test_mb import log_num as _log

TEST = "test"
FAIL = "fail"


def _jsf(e, name):
    return e.fld(e.v("js"), name)


def _def(e, kind, *fields):
    return e.call(_jsf(e, kind), e.rec(*fields))


def _fn(e, params, ret):
    return _def(e, "fn", e.p("params", e.tup(*params)), e.p("ret", ret))


def _bytes_t(e):
    return e.call(e.mb.types_array(), e.mb.types_byte())


def _utf8(e, text):
    return e.call(e.mb.eval_str_utf8(), text)


def module(e, kind):
    top = []
    top.append(e.let("js", e.import_local("js", "js-es2020.atz")))
    top.append(e.let("lib", e.import_local("lib", "reference-test-lib.atz")))
    top.append(e.let("m", e.call(_jsf(e, "new"), e.tup())))
    number, string = _jsf(e, "number"), _jsf(e, "string")
    top.append(e.let("point", _def(e, "object", e.p("name", e.s("Point")))))
    top.append(
        _def(
            e,
            "members",
            e.p("object", e.v("point")),
            e.p("fields", e.rec(e.p("x", number))),
            e.p("methods", e.rec()),
        )
    )
    for name, js_name, ty_ in [
        ("log", "console.log", _fn(e, [string], _jsf(e, "void"))),
        ("str", "String", _fn(e, [number], string)),
    ]:
        top.append(e.let(name, _def(e, "global_fn", e.p("name", e.s(js_name)), e.p("ty", ty_))))
    shared_read, keep_mut, assign_through = [
        e.lower(e.fld(e.v("lib"), f)) for f in ["shared_read", "keep_mut", "assign_through"]
    ]
    stmts = [
        e.let("n", e.mb.as_(e.n(5), e.lower(number))),
        _log(e, "shared", e.call(shared_read, e.v("n"))),
        e.let("a1", e.call(assign_through, e.v("n"))),
        _log(e, "assign", e.v("n")),
        _log(e, "through", e.v("a1")),
    ]
    if kind == FAIL:
        # a kept mutable reference to a slot value: refused
        stmts.append(e.let("k", e.call(keep_mut, e.v("n"))))
    stmts += [
        e.let("p", e.mb.as_(e.rec(e.p("x", e.n(1))), e.lower(e.v("point")))),
        e.mb.set(e.fld(e.call(keep_mut, e.v("p")), "x"), e.n(11)),
        _log(e, "field", e.fld(e.v("p"), "x")),
    ]
    top.append(tm.module_must(e, e.call_m(e.v("m"), "run", e.stage(e.seq(*stmts)))))
    top.append(
        e.let(
            "out",
            tm.module_must(e, e.call_m(e.v("m"), "render", e.rec(e.p("frames", e.s("frames.json"))))),
        )
    )
    top.append(
        e.ret(
            e.call(
                e.mb.builtin("dir"),
                e.map_new(
                    e.mb.types_string(),
                    _bytes_t(e),
                    e.p(
                        "main.js",
                        _utf8(e, e.cat(e.fld(e.v("out"), "js"), e.s("//# sourceMappingURL=main.js.map\n"))),
                    ),
                    e.p("main.js.map", _utf8(e, e.fld(e.v("out"), "map"))),
                    e.p("frames.json", _utf8(e, e.fld(e.v("out"), "frames"))),
                ),
            )
        )
    )
    return top
