"""json-js-test.atz: json-js.atz under node (tests/json-js/json-js-test.att compares its lines): documents parsed and
echoed compactly through the parser and writer (nesting, escapes both ways, a surrogate pair, UTF-8 text, numbers
kept as their text), malformed documents (their error codes), and the writer's own number pieces (`int`, and a
bigint beyond a double's exact range)."""

from .. import target_mb as tm
from . import json_js

# (document, what the echo prints)
DOCS = [
    ' { "a" : [1, -2.5e3, true, false, null], "b": {"c": "x\\ty"} } ',
    '"\\u00e9\\ud83d\\ude00 \\" \\\\ \\/ \\b\\f\\n\\r\\t\\u0001"',
    '"é😀"',
    "[]",
    "{}",
    '{"a": 1} x',
    '"\\q"',
    "[1, 2",
    '"\\udc00"',
]


def module(e):
    mb = e.mb
    top = [
        e.let("js", e.import_local("js", json_js.JS_FILE)),
        e.let("jj", e.import_local("jj", json_js.FILE)),
        e.let("m", e.call(e.fld(e.v("js"), "new"), e.tup())),
    ]

    def jsf(name):
        return e.fld(e.v("js"), name)

    def jdef(kind, *fields):
        return e.call(jsf(kind), e.rec(*fields))

    def fn_t(params, ret):
        return jdef("fn", e.p("params", e.tup(*params)), e.p("ret", ret))

    string, number = jsf("string"), jsf("number")
    top.append(e.let("log", jdef("global_fn", e.p("name", e.s("console.log")), e.p("ty", fn_t([string], jsf("void"))))))
    top.append(e.let("str", jdef("global_fn", e.p("name", e.s("String")), e.p("ty", fn_t([number], string)))))

    def lo(name):
        return e.lower(e.v(name))

    def s_(text):
        return mb.as_(e.s(text), e.lower(string))

    def piece(name, *args):
        return e.p(name, e.call(e.fld(e.v("w"), name), args[0] if args else e.tup()))

    echo_body = e.seq(
        e.let("p", e.call(e.lower(e.fld(e.v("jj"), "parser", "new")), e.v("text"))),
        e.let("w", e.call(e.lower(e.fld(e.v("jj"), "writer", "new")), e.tup())),
        e.ret(
            e.mb.labeled(
                "doc",
                e.mb.loop(
                    e.match_of(
                        e.call(e.fld(e.v("p"), "next"), e.tup()),
                        "ev",
                        None,
                        e.p("end", e.mb.return_to("doc", e.call(e.fld(e.v("w"), "text"), e.tup()))),
                        e.p(
                            "error",
                            e.mb.return_to("doc", mb.operator_add(s_("json error "), e.call(lo("str"), e.v("ev")))),
                        ),
                        piece("null"),
                        piece("bool", e.v("ev")),
                        piece("number", e.v("ev")),
                        piece("string", e.v("ev")),
                        piece("key", e.v("ev")),
                        piece("object_begin"),
                        piece("object_end"),
                        piece("array_begin"),
                        piece("array_end"),
                    )
                ),
            )
        ),
    )
    top.append(
        e.let(
            "echo",
            jdef(
                "func_declare",
                e.p("name", e.s("echo")),
                e.p("params", e.tup(e.s("text"))),
                e.p("ty", fn_t([string], string)),
            ),
        )
    )
    top.append(e.let("echo", jdef("func_impl", e.p("dep", e.v("echo")), e.p("body", e.stage(echo_body)))))
    staged = [e.call(lo("log"), e.call(lo("echo"), s_(doc))) for doc in DOCS]
    staged += [
        e.let("w2", e.call(e.lower(e.fld(e.v("jj"), "writer", "new")), e.tup())),
        e.call(e.fld(e.v("w2"), "array_begin"), e.tup()),
        e.call(e.fld(e.v("w2"), "int"), mb.as_(e.n(42), e.lower(number))),
        e.call(e.fld(e.v("w2"), "int"), mb.as_(e.n(-0.5), e.lower(number))),
        # 2^53 + 1, summed at run time (a literal is a double: it cannot hold the value)
        e.let("big", mb.as_(e.n(9007199254740992), e.lower(jsf("bigint")))),
        e.call(e.fld(e.v("w2"), "bigint"), mb.operator_add(e.v("big"), mb.as_(e.n(1), e.lower(jsf("bigint"))))),
        e.call(e.fld(e.v("w2"), "array_end"), e.tup()),
        e.call(lo("log"), e.call(e.fld(e.v("w2"), "text"), e.tup())),
    ]
    top.append(tm.module_must(e, e.call_m(e.v("m"), "run", e.stage(e.seq(*staged)))))
    top.append(e.let("out", tm.module_must(e, e.call_m(e.v("m"), "render", e.rec(e.p("frames", e.s("frames.json")))))))
    top.append(
        e.ret(
            e.call(
                mb.builtin("app"),
                e.rec(
                    e.p("executor", e.opt_some(mb.types_string(), e.s("node"))),
                    e.p("bytes", e.call(mb.eval_str_utf8(), e.fld(e.v("out"), "js"))),
                ),
            )
        )
    )
    return top
