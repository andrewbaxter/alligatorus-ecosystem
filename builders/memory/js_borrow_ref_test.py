"""js-borrow-ref-test.atz: lifetimes.atz borrows on the js target (the value model of
docs/borrows-per-target-2026-11-20.md: a reference to an object place is the object, to a slot value the value), built
to a directory and run under node (tests/memory/js-borrow-ref-test.sh checks the lines and the source map):
- `field 5`: an owned local object's (`destructor.local`) field assigned in a function taking a mutable borrow of it;
- `size 1`: an owned local `Map` grown by a mutating method (`set`) called in a function taking a mutable borrow of it;
- `shared 3`: an owned local number read in a function taking a shared borrow of it;
- `level 6`: an object owned through a lifetime set (`lifetimes.own`), a field assigned, read through `L0`.
The `-err` variants are build failures (tests/memory/js-borrow-ref-test-err-*.att): a mutable borrow of a slot value (a
number, an object's number field) cannot be kept (bound, passed, returned) on this target, and a mutable borrow of an
object (a plain object, an owned handle) passed to a function cannot replace the object in the caller (`write` through
a kept reference).
"""

from .. import target_mb as tm
from ..eco_mb import p
from ..javascript.js_reference_test import _bytes_t, _def, _fn, _jsf, _utf8
from ..javascript.js_test_mb import log_num as _log

TEST = "test"
ERR_BIND = "err_bind"
ERR_PASS = "err_pass"
ERR_RET = "err_ret"
ERR_PART = "err_part"
ERR_SET = "err_set"
ERR_SWAP = "err_swap"


def module(e, kind):
    top = [
        e.let("js", e.import_local("js", "js-es2020.atz")),
        e.let("lt", e.import_local("lifetimes", "lifetimes.atz")),
        e.let("destructor", e.import_local("destructor", "destructor-sys.atz")),
        e.let("m", e.call(_jsf(e, "new"), e.tup())),
        e.let("number", _jsf(e, "number")),
        e.let("point", _def(e, "object", e.p("name", e.s("Point")))),
        _def(e, "members", p("object", e.v("point")), p("fields", e.rec(p("x", e.v("number")))), p("methods", e.rec())),
        e.let("map_t", _def(e, "object", e.p("name", e.s("Map")))),
        _def(
            e,
            "members",
            p("object", e.v("map_t")),
            p("fields", e.rec(p("size", e.v("number")))),
            p("methods", e.rec(p("set", _fn(e, [_jsf(e, "string"), e.v("number")], e.v("map_t"))))),
        ),
    ]
    string, void = _jsf(e, "string"), _jsf(e, "void")
    for name, js_name, ty_ in [
        ("log", "console.log", _fn(e, [string], void)),
        ("str", "String", _fn(e, [e.v("number")], string)),
        ("map_new", "Map", _def(e, "ctor", p("params", e.tup()), p("ret", e.v("map_t")))),
    ]:
        top.append(e.let(name, _def(e, "global_fn", p("name", e.s(js_name)), p("ty", ty_))))
    # the owned locals the checks lend by reference (a plain value never converts to a borrow)
    for name in ["number", "point", "map_t"]:
        top.append(e.let(name + "_own", e.fld(e.call(e.fld(e.v("destructor"), "local"), e.v(name)), "own")))
    for name, of in [
        ("point_mut", ("mut_type", "point")),
        ("map_mut", ("mut_type", "map_t")),
        ("number_mut", ("mut_type", "number")),
        ("number_ref", ("ref_type", "number")),
    ]:
        top.append(e.let(name, e.call(e.fld(e.v("lt"), of[0]), e.v(of[1]))))
    # the owned handle of the swap check: an object adopted by a destructor type whose destroy does nothing
    top.append(
        e.let(
            "blk",
            e.call(e.fld(e.v("destructor"), "type"), e.rec(p("under", e.v("point")), p("destroy", e.stage(e.seq())))),
        )
    )
    for f in ["own", "mut"]:
        top.append(e.let("blk_" + f, e.fld(e.v("blk"), f)))
    top.append(e.let("lset", e.call(e.fld(e.v("lt"), "set"), e.rec(p("name", e.s("b")), p("count", e.n(1))))))
    top.append(e.let("lown", e.call(e.fld(e.v("lt"), "own"), e.rec(p("set", e.v("lset")), p("under", e.v("point"))))))
    top.append(
        e.let(
            "l0",
            e.call(e.fld(e.v("lt"), "at"), e.rec(p("set", e.v("lset")), p("index", e.n(0)), p("under", e.v("point")))),
        )
    )

    def func(name, params, ret, body):
        """A js function `name` over the parameters `params` (name, type variable) returning the type variable `ret`
        (None: void), its body staged over the parameter names."""
        top.append(
            e.let(
                name,
                _def(
                    e,
                    "func_fn",
                    p("mod", e.v("m")),
                    p("name", e.s(name)),
                    p("params", e.tup(*[e.s(pn) for pn, _ in params])),
                    p("ty", _fn(e, [e.v(pt) for _, pt in params], e.v(ret) if ret is not None else void)),
                    p("body", e.stage(e.seq(body))),
                ),
            )
        )

    func("setx", [("m", "point_mut"), ("v", "number")], None, e.mb.set(e.fld(e.v("m"), "x"), e.v("v")))
    func("put", [("m", "map_mut")], None, e.call_m(e.v("m"), "set", e.tup(e.s("k"), e.n(1))))
    func("getn", [("r", "number_ref")], "number", e.ret(e.v("r")))
    if kind == ERR_PASS:
        # a mutable borrow of a number passed: the callee's variable would be a copy
        func("setn", [("m", "number_mut"), ("v", "number")], None, e.mb.set(e.v("m"), e.v("v")))
    if kind == ERR_RET:
        # a mutable borrow of a number returned: the result would be a copy
        func("keep", [("m", "number_mut")], "number_mut", e.ret(e.v("m")))
    if kind == ERR_SET:
        # the object replaced through a mutable borrow of it: the caller's variable would keep the old object
        func("setp", [("m", "point_mut"), ("v", "point")], None, e.mb.set(e.v("m"), e.v("v")))
    if kind == ERR_SWAP:
        # the handle replaced through a mutable borrow of it: the caller's variable would keep the old handle
        func(
            "swap",
            [("b", "blk_mut")],
            None,
            e.seq(
                e.let("nb", e.mb.as_(e.mb.as_(e.rec(p("x", e.n(42))), e.lower(e.v("point"))), e.lower(e.v("blk_own")))),
                e.mb.set(e.v("b"), e.call(e.fld(e.v("nb"), "move"), e.tup())),
            ),
        )

    def lo(name):
        return e.lower(e.v(name))

    def point(x, owned):
        return e.mb.as_(e.mb.as_(e.rec(p("x", e.n(x))), lo("point")), lo(owned))

    stmts = [
        e.let("pt", point(1, "point_own")),
        e.call(lo("setx"), e.tup(e.v("pt"), e.n(5))),
        _log(e, "field", e.fld(e.v("pt"), "x")),
        e.let("mp", e.mb.as_(e.call(lo("map_new"), e.tup()), lo("map_t_own"))),
        e.call(lo("put"), e.v("mp")),
        _log(e, "size", e.fld(e.v("mp"), "size")),
        e.let("n", e.mb.as_(e.n(3), lo("number_own"))),
        _log(e, "shared", e.call(lo("getn"), e.v("n"))),
    ]
    if kind == ERR_BIND:
        stmts += [e.let("nm", e.mb.as_(e.v("n"), lo("number_mut"))), e.mb.set(e.v("nm"), e.n(2))]
    if kind == ERR_PASS:
        stmts.append(e.call(lo("setn"), e.tup(e.v("n"), e.n(7))))
    if kind == ERR_RET:
        stmts.append(e.call(lo("keep"), e.v("n")))
    if kind == ERR_PART:
        stmts += [e.let("pm", e.mb.as_(e.fld(e.v("pt"), "x"), lo("number_mut"))), e.mb.set(e.v("pm"), e.n(2))]
    if kind == ERR_SET:
        stmts.append(e.call(lo("setp"), e.tup(e.v("pt"), e.mb.as_(e.rec(p("x", e.n(8))), lo("point")))))
    if kind == ERR_SWAP:
        stmts += [e.let("b", point(1, "blk_own")), e.call(lo("swap"), e.v("b"))]
    stmts += [
        e.let("o", point(1, "lown")),
        e.mb.set(e.fld(e.v("o"), "x"), e.n(6)),
        e.let("ol", e.mb.as_(e.v("o"), lo("l0"))),
        _log(e, "level", e.fld(e.v("ol"), "x")),
    ]
    top.append(tm.module_must(e, e.call_m(e.v("m"), "run", e.stage(e.seq(*stmts)))))
    top.append(e.let("out", tm.module_must(e, e.call_m(e.v("m"), "render", e.rec(p("frames", e.s("frames.json")))))))
    top.append(
        e.ret(
            e.call(
                e.mb.builtin("dir"),
                e.map_new(
                    e.mb.types_string(),
                    _bytes_t(e),
                    p("main.js", _utf8(e, e.cat(e.fld(e.v("out"), "js"), e.s("//# sourceMappingURL=main.js.map\n")))),
                    p("main.js.map", _utf8(e, e.fld(e.v("out"), "map"))),
                    p("frames.json", _utf8(e, e.fld(e.v("out"), "frames"))),
                ),
            )
        )
    )
    return top
