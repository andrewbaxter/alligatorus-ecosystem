"""js-const-test.atz (`lib`) and js-const-app-test.atz (`app`): constant data as js dependencies (`js.data_dep`). The
library makes a `Uint8Array` and an `Int32Array` (negative and 32-bit values) dependency and three function
dependencies reading them, two over the same bytes; the app imports the library, calls the functions and reads the
`Int32Array` in its own body too (tests/javascript/js-const-app-test.att runs it under node and checks that each
array is one module constant: defined once whatever uses it, every use that array). js-fail-data.atz
(js_fail_test.py) is a value out of its element type's range."""

from .. import target_mb as tm

BYTES = [1, 2, 250]
INTS = [-5, 70000, 2147483647, -2147483648]


def _jsf(e, name):
    return e.fld(e.v("js"), name)


def _def(e, kind, *fields):
    return e.call(_jsf(e, kind), e.rec(*fields))


def _fn(e, params, ret):
    return _def(e, "fn", e.p("params", e.tup(*params)), e.p("ret", ret))


def _dep(e, top, bind, params, ty_, code):
    """The function dependency `bind` (declared, then given the staged body `code`)."""
    declared = _def(
        e, "func_declare", e.p("name", e.s(bind)), e.p("params", e.tup(*[e.s(n) for n in params])), e.p("ty", ty_)
    )
    top.append(e.let(bind, declared))
    top.append(e.let(bind, _def(e, "func_impl", e.p("dep", e.v(bind)), e.p("body", e.stage(code)))))


def _data(e, top, bind, array, values):
    ints = e.list_new(e.mb.types_int(), *[e.int_of(v) for v in values])
    dep = _def(e, "data_dep", e.p("name", e.s(bind)), e.p("ty", e.fld(_jsf(e, array), "type")), e.p("values", ints))
    top.append(e.let(bind, dep))


def module(e, part):
    top = [e.let("js", e.import_local("js", "js-es2020.atz"))]
    number = lambda: _jsf(e, "number")  # noqa: E731
    lnum = lambda: e.lower(_jsf(e, "number"))  # noqa: E731
    if part == "lib":
        _data(e, top, "bytes", "uint8array", BYTES)
        _data(e, top, "ints", "int32array", INTS)
        _dep(
            e,
            top,
            "byte_at",
            ["i"],
            _fn(e, [number()], number()),
            e.seq(e.ret(e.call_m(e.lower(e.v("bytes")), "at", e.v("i")))),
        )
        _dep(e, top, "bytes_len", [], _fn(e, [], number()), e.seq(e.ret(e.fld(e.lower(e.v("bytes")), "length"))))
        _dep(
            e,
            top,
            "int_at",
            ["i"],
            _fn(e, [number()], number()),
            e.seq(e.ret(e.call_m(e.lower(e.v("ints")), "at", e.v("i")))),
        )
        exports = [e.p(n, e.v(n)) for n in ["ints", "byte_at", "bytes_len", "int_at"]]
        top.append(e.ret(e.rec(*exports)))
        return top
    top.append(e.let("lib", e.import_local("lib", "js-const-test.atz")))
    top.append(e.let("m", e.call(_jsf(e, "new"), e.tup())))
    string = _jsf(e, "string")
    for name, js_name, ty_ in [
        ("log", "console.log", _fn(e, [string], _jsf(e, "void"))),
        ("str", "String", _fn(e, [number()], _jsf(e, "string"))),
    ]:
        top.append(e.let(name, _def(e, "global_fn", e.p("name", e.s(js_name)), e.p("ty", ty_))))

    def lib(name):
        return e.lower(e.fld(e.v("lib"), name))

    def log(label, n):
        text = e.mb.operator_add(e.mb.as_(e.s(label + " "), e.lower(_jsf(e, "string"))), e.call(e.lower(e.v("str")), n))
        return e.call(e.lower(e.v("log")), text)

    staged = e.seq(
        *[log("byte %d" % i, e.call(lib("byte_at"), e.mb.as_(e.n(i), lnum()))) for i in range(len(BYTES))],
        log("bytes len", e.call(lib("bytes_len"), e.tup())),
        *[log("int %d" % i, e.call(lib("int_at"), e.mb.as_(e.n(i), lnum()))) for i in range(len(INTS))],
        # the app's own body reads the library's array: the module's one constant
        log("ints len", e.fld(lib("ints"), "length")),
        log("ints[1]", e.call_m(lib("ints"), "at", e.mb.as_(e.n(1), lnum()))),
    )
    top.append(tm.module_must(e, e.call_m(e.v("m"), "run", e.stage(staged))))
    top.append(e.let("out", tm.module_must(e, e.call_m(e.v("m"), "render", e.rec(e.p("frames", e.s("frames.json")))))))
    files = e.map_new(
        e.mb.types_string(),
        e.call(e.mb.types_array(), e.mb.types_byte()),
        e.p("main.js", e.call(e.mb.eval_str_utf8(), e.fld(e.v("out"), "js"))),
    )
    top.append(e.ret(e.call(e.mb.builtin("dir"), files)))
    return top
