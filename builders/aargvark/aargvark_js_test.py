"""aargvark-js-test.atz: the shared cases (cases.py) on the js target (aargvark-js.atz), a js app
(tests/aargvark/aargvark-js-test.att runs it under node and compares its lines): each parse case's result and each
line case's split (and, for a completion, the parse of what it yields) logged as aargvark-text.atz's debug text,
the same text every target's test logs.

With `text` (aargvark-js-text-test.atz) each parse case's result is rendered instead: help as help text (and the
readme syntax's styled once), errors as the error report, completions as completion lines, values as debug text.

With `argv` (aargvark-js-argv.atz) the app is node's entry point (`main`) over the readme syntax, its value logged
as debug text: tests/aargvark/aargvark-js-argv.att builds it to a directory and runs it with real arguments."""

from .. import target_mb as tm_
from ..eco_mb import p
from ..javascript.js_data_test import _bytes_t, _utf8

from . import aargvark, aargvark_js, cases, fixture
from .syntax import MODES, T_MODE, T_RESULT

SYNTAXES = [("u", fixture.ultrathon), ("t", fixture.tool), ("c", fixture.chat)]
FNS = ["parse", "line", "help", "error", "complete", "debug", "debug_line", "main"]


def _host_block(e):
    """The module's compile-time block: every syntax built and laid out on js; the pieces the staged code uses
    returned as a record (each `<syntax>_<piece>`)."""
    blk = [
        e.let("ag", e.import_local("ag", aargvark.FILE)),
        e.let("agj", e.import_local("agj", aargvark_js.FILE)),
    ]

    def vt(tag, *args_):
        return e.call(e.fld(e.v("ag"), "vt", tag), args_[0] if args_ else e.tup())

    out = []
    for prefix, build in SYNTAXES:
        build(e, blk)
        blk.append(e.let(prefix + "_spec", e.v("spec")))
        blk.append(e.let(prefix, e.call(e.fld(e.v("agj"), "build"), e.rec(p("spec", e.v("spec"))))))
        lay = e.fld(e.v(prefix), "layout")
        spec = e.v(prefix + "_spec")

        def member(decl_name, index, spec=spec):
            return e.call_m(e.call_m0(e.call_m(spec, "fixed", e.s(decl_name)), "members"), "get", e.int_of(index))

        out += [
            *[p(prefix + "_" + fn, e.fld(e.v(prefix), fn)) for fn in FNS],
            p(prefix + "_tokens", e.call_m(lay, "type_of", vt("list", vt("string")))),
            *[p(prefix + "_mode_" + m, e.call_m(lay, "ctor", member(T_MODE, i))) for i, m in enumerate(MODES)],
            p(prefix + "_value", e.call_m(lay, "ctor", member(T_RESULT, 0))),
        ]
    blk.append(e.ret(e.rec(*out)))
    return blk


def module(e, variant=None):
    mb = e.mb
    top = [
        e.let("js", e.import_local("js", "js-es2020.atz")),
        e.let("k", e.lower(e.seq(*_host_block(e)))),
        e.let("m", e.call(e.fld(e.v("js"), "new"), e.tup())),
    ]

    def jsf(name):
        return e.fld(e.v("js"), name)

    string, number = jsf("string"), jsf("number")
    top.append(
        e.let(
            "log",
            e.call(
                jsf("global_fn"),
                e.rec(
                    p("name", e.s("console.log")),
                    p("ty", e.call(jsf("fn"), e.rec(p("params", e.tup(string)), p("ret", jsf("void"))))),
                ),
            ),
        )
    )

    def lk(name):
        return e.lower(e.fld(e.v("k"), name))

    def s_(text):
        return mb.as_(e.s(text), e.lower(string))

    def log(text):
        return e.call(e.lower(e.v("log")), text)

    def call(prefix, fn, *args_):
        return e.call(lk(prefix + "_" + fn), args_[0] if len(args_) == 1 else e.tup(*args_))

    def parse(prefix, tokens_expr, mode):
        return call(prefix, "parse", tokens_expr, e.call(lk(prefix + "_mode_" + mode), e.tup()))

    def tokens(prefix, toks):
        return mb.as_(e.tup(*[s_(x) for x in toks]), lk(prefix + "_tokens"))

    staged = []
    if variant == "argv":
        staged.append(log(call("u", "debug", e.call(lk("u_value"), call("u", "main", e.tup())))))
    elif variant == "text":
        bool_t = e.lower(jsf("bool"))
        for prefix, cases_ in cases.PARSE_CASES:
            for toks, mode in cases_:
                staged.append(e.let("__tk", tokens(prefix, toks)))
                staged.append(e.let("__r", parse(prefix, e.v("__tk"), mode)))
                staged.append(
                    e.match_of(
                        e.v("__r"),
                        "__x",
                        None,
                        p("value", log(call(prefix, "debug", e.v("__r")))),
                        p("help", log(call(prefix, "help", e.v("__x"), mb.as_(e.b(False), bool_t)))),
                        p("error", log(call(prefix, "error", s_(prefix), e.v("__tk"), e.v("__x")))),
                        p("complete", log(call(prefix, "complete", e.v("__x")))),
                    )
                )
        staged.append(
            e.match_of(
                parse("u", tokens("u", ["-h"]), "run"),
                "__x",
                e.seq(),
                p("help", log(call("u", "help", e.v("__x"), mb.as_(e.b(True), bool_t)))),
            )
        )
    else:
        for prefix, cases_ in cases.PARSE_CASES:
            for toks, mode in cases_:
                staged.append(log(call(prefix, "debug", parse(prefix, tokens(prefix, toks), mode))))
        for prefix, text, cursor in cases.LINE_CASES:
            staged.append(e.let("__l", call(prefix, "line", s_(text), mb.as_(e.n(cursor), e.lower(number)))))
            staged.append(log(call(prefix, "debug_line", e.v("__l"))))
            if cursor >= 0:
                staged.append(
                    e.match_of(
                        e.v("__l"),
                        "__ok",
                        e.seq(),
                        p(
                            "ok",
                            log(
                                call(
                                    prefix,
                                    "debug",
                                    call(prefix, "parse", e.fld(e.v("__ok"), "tokens"), e.fld(e.v("__ok"), "mode")),
                                )
                            ),
                        ),
                    )
                )
    top.append(tm_.module_must(e, e.call_m(e.v("m"), "run", e.stage(e.seq(*staged)))))
    top.append(e.let("out", e.call_m(e.v("m"), "render", e.rec(p("frames", e.s("frames.json"))))))
    if variant == "argv":
        top.append(
            e.ret(
                e.call(
                    mb.builtin("dir"),
                    e.map_new(mb.types_string(), _bytes_t(e), p("main.js", _utf8(e, e.fld(e.v("out"), "js")))),
                )
            )
        )
    else:
        top.append(
            e.ret(
                e.call(
                    mb.builtin("app"),
                    e.rec(
                        p("executor", e.opt_some(mb.types_string(), e.s("node"))),
                        p("bytes", e.call(mb.eval_str_utf8(), e.fld(e.v("out"), "js"))),
                    ),
                )
            )
        )
    return top
