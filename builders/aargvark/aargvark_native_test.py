"""aargvark-wasm-test.atz / aargvark-llvm-test.atz: the shared cases (cases.py) on the native targets
(aargvark-wasm.atz, a WASI app run by wasmtime; aargvark-llvm.atz, a libc executable): each parse case's result and
each line case's split (and, for a completion, the parse of what it yields) written to stdout as aargvark-text.atz's
debug text, one per line: the same text every target's test logs (tests/aargvark/aargvark-<target>-test.att compare
it).

The strings are the layer's owned byte vecs (its `strings`): each token is a copy of a text constant pushed onto a new
token list, the list moved into `parse`, every result moved into `debug` and the text it yields written out. A line
case splits its text twice: once for its debug text, once for the parse of its tokens (each split result is
consumed: by `debug_line`, by the match taking its tokens).

With `argv` (aargvark-<target>-argv.atz) the app is the layer's entry point (`main`) over the readme syntax, its
value written as debug text: tests/aargvark/aargvark-<target>-argv.att run the built app with real arguments (WASI:
wasmtime's arguments and `--env`; libc: `main`'s `argc`/`argv`, the environment)."""

from ..eco_mb import p
from ..llvm import kit as llvm_kit
from ..root_mode import APP, root_mode_finish
from ..target_mb import conv
from ..wasm import kit as wasm_kit
from ..wasm.text_test_wasm import app_start, print_str
from . import aargvark, aargvark_native, cases, fixture
from .syntax import MODES, T_MODE, T_RESULT

WASM = aargvark_native.WASM
LLVM = aargvark_native.LLVM
FILES = {WASM: "aargvark-wasm-test.atz", LLVM: "aargvark-llvm-test.atz"}
ARGV_FILES = {WASM: "aargvark-wasm-argv.atz", LLVM: "aargvark-llvm-argv.atz"}
SYNTAXES = [("u", fixture.ultrathon), ("t", fixture.tool), ("c", fixture.chat)]
FNS = ["parse", "line", "debug", "debug_line"]


def _host_block(e, kind, syntaxes):
    """The module's compile-time block: every syntax built and laid out on the target; the pieces the staged code
    uses returned as a record (each `<syntax>_<piece>`, and the layer's `strings`)."""
    blk = [
        e.let("ag", e.import_local("ag", aargvark.FILE)),
        e.let("agn", e.import_local("agn", aargvark_native.FILES[kind])),
    ]

    def vt(tag, *args_):
        return e.call(e.fld(e.v("ag"), "vt", tag), args_[0] if args_ else e.tup())

    out = [p("str_" + name, e.fld(e.v("agn"), "strings", name)) for name in ["own", "new", "str_of"]]
    for prefix, build in syntaxes:
        build(e, blk)
        blk.append(e.let(prefix + "_spec", e.v("spec")))
        blk.append(e.let(prefix, e.call(e.fld(e.v("agn"), "build"), e.rec(p("spec", e.v("spec"))))))
        lay = e.fld(e.v(prefix), "layout")
        spec = e.v(prefix + "_spec")

        def member(decl_name, index, spec=spec):
            return e.call_m(e.call_m0(e.call_m(spec, "fixed", e.s(decl_name)), "members"), "get", e.int_of(index))

        tokens = e.call_m(lay, "laid_vec", vt("list", vt("string")))
        out += [
            *[p(prefix + "_" + fn, e.fld(e.v(prefix), fn)) for fn in FNS + ["main"]],
            p(prefix + "_value", e.call_m(lay, "ctor", member(T_RESULT, 0))),
            p(prefix + "_tokens_new", e.fld(tokens, "new")),
            p(prefix + "_tokens_own", e.fld(tokens, "own")),
            *[p(prefix + "_mode_" + m, e.call_m(lay, "ctor", member(T_MODE, i))) for i, m in enumerate(MODES)],
        ]
    blk.append(e.ret(e.rec(*out)))
    return blk


class _Wasm:
    """The WASI app: text constants as `cstr_dep`s, `fd_write` to stdout, `_start` over the body."""

    def __init__(self, e):
        self.e = e
        self.k = wasm_kit.Kit(e)

    def bind(self, top):
        self.k.bind(top)

    def text(self, out, name, value):
        self.k.text(out, name, value)

    def i32(self, n):
        return self.k.i32(n)

    def write(self, view):
        return print_str(self.e, self.k, view)

    def main_args(self):
        return []

    def finish(self, top, staged, extra):
        return app_start(self.e, self.k, top, [], staged, extra)


class _Llvm:
    """The libc executable: text constants as `cstr_dep`s, `write` to stdout, `main` over the body."""

    def __init__(self, e):
        self.e = e
        self.k = llvm_kit.Kit(e)

    def bind(self, top):
        e = self.e
        self.k.bind(top)
        top.append(e.let("ll", e.call(e.fld(e.v("llvm"), "new"), e.tup())))
        top.append(e.let("c", e.import_local("c", "libc-2.42.atz")))

    def text(self, out, name, value):
        self.k.text(out, name, value)

    def i32(self, n):
        return self.k.num(n, "t_i32")

    def write(self, view):
        e, k = self.e, self.k
        return e.seq(
            e.let("__wv", view),
            e.seq(
                k.lib(
                    "c",
                    "write",
                    k.num(1, "t_i32"),
                    conv(e, k.lof("llvm", "ptr_cast"), e.fld(e.v("__wv"), "data"), k.lo("t_pv")),
                    k.numc(e.fld(e.v("__wv"), "len"), "t_u64"),
                ),
                e.seq(),
            ),
        )

    def main_args(self):
        return [self.e.v("argc"), self.e.v("argv")]

    def finish(self, top, staged, extra):
        e, k = self.e, self.k
        top.extend(extra)
        top.append(e.let("t_ppu8", k.ptr_t("t_pu8")))
        top.append(
            e.call(
                k.llvm("export_fn"),
                e.rec(
                    p("mod", e.v("ll")),
                    p("name", e.s("main")),
                    p("params", e.tup(e.s("argc"), e.s("argv"))),
                    p("ty", k.fn_t(["t_i32", "t_ppu8"], "t_i32")),
                    p("body", e.stage(e.seq(*staged, e.ret(k.num(0, "t_i32"))))),
                ),
            )
        )
        top.append(root_mode_finish(APP, e, e.v("llvm"), e.v("ll")))
        return top


def module(e, kind, variant=None):
    tg = _Wasm(e) if kind == WASM else _Llvm(e)
    top = []
    tg.bind(top)
    syntaxes = SYNTAXES[:1] if variant == "argv" else SYNTAXES
    extra = [e.let("k", e.lower(e.seq(*_host_block(e, kind, syntaxes))))]
    texts = {}

    def text(value):
        """The name of the text constant of `value` (each distinct text one constant)."""
        if value not in texts:
            texts[value] = "s%d" % len(texts)
            tg.text(extra, texts[value], value)
        return texts[value]

    def lk(name):
        return e.lower(e.fld(e.v("k"), name))

    def view(value):
        return e.mb.as_(e.call(e.lower(e.v(text(value))), e.tup()), lk("str_str_of"))

    def call(prefix, fn, *args_):
        return e.call(lk(prefix + "_" + fn), args_[0] if len(args_) == 1 else e.tup(*args_))

    def copy(value, bind):
        """Statements binding `bind` to a new owned string of `value`."""
        return [
            e.let(bind, e.mb.as_(e.call(lk("str_new"), e.tup()), lk("str_own"))),
            e.call(e.fld(e.v(bind), "extend"), view(value)),
        ]

    def line_out(string_expr):
        """Statements writing the owned string `string_expr` and a newline."""
        return [
            e.let("__o", string_expr),
            tg.write(e.call(e.fld(e.v("__o"), "slice"), e.tup())),
            tg.write(view("\n")),
        ]

    def scoped(*stmts):
        return e.seq(*stmts, e.seq())

    staged = []
    if variant == "argv":
        main_args = tg.main_args()
        root = call("u", "main", *main_args) if main_args else e.call(lk("u_main"), e.tup())
        staged.append(scoped(*line_out(call("u", "debug", e.call(lk("u_value"), root)))))
        return tg.finish(top, staged, extra)
    for prefix, cases_ in cases.PARSE_CASES:
        for toks, mode in cases_:
            stmts = [e.let("__tk", e.mb.as_(e.call(lk(prefix + "_tokens_new"), e.tup()), lk(prefix + "_tokens_own")))]
            for i, tok in enumerate(toks):
                stmts += copy(tok, "__t%d" % i)
                stmts.append(e.call(e.fld(e.v("__tk"), "push"), e.call(e.fld(e.v("__t%d" % i), "move"), e.tup())))
            mode_v = e.call(lk(prefix + "_mode_" + mode), e.tup())
            stmts += line_out(
                call(prefix, "debug", call(prefix, "parse", e.call(e.fld(e.v("__tk"), "move"), e.tup()), mode_v))
            )
            staged.append(scoped(*stmts))
    for prefix, line_text, cursor in cases.LINE_CASES:
        staged.append(
            scoped(
                *copy(line_text, "__lt"),
                e.let("__l", call(prefix, "line", e.call(e.fld(e.v("__lt"), "move"), e.tup()), tg.i32(cursor))),
                *line_out(call(prefix, "debug_line", e.v("__l"))),
            )
        )
        if cursor >= 0:
            staged.append(
                scoped(
                    *copy(line_text, "__lt"),
                    e.match_of(
                        call(prefix, "line", e.call(e.fld(e.v("__lt"), "move"), e.tup()), tg.i32(cursor)),
                        "__ok",
                        e.seq(),
                        p(
                            "ok",
                            scoped(
                                *line_out(
                                    call(
                                        prefix,
                                        "debug",
                                        call(prefix, "parse", e.fld(e.v("__ok"), "tokens"), e.fld(e.v("__ok"), "mode")),
                                    )
                                )
                            ),
                        ),
                    ),
                )
            )
    return tg.finish(top, staged, extra)
