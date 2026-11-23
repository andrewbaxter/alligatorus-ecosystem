"""jiff-<kit>-test-now.atz (table.NOW_ROOTS: llvm, js): the now area's check apps. Each prints `system_report`'s
lines (now.py: the platform's system time zone, clocks and `now`) to stdout and exits 0; tests/jiff/jiff-now.py runs
the built app under each `TZ` case and compares the lines with the oracle's (now.py `oracle_python`; the unset `TZ`
case's computed by the check on the machine it runs on).

The module giving `system_report` is the platform's now area:

- llvm: an app whose `main` writes the report with libc's `write`, built for Linux and for WASI (registry.py: a file
  per triple, each importing the kit's build for it) over the triple's now area (`NOW_FILES`: jiff-now-linux.atz,
  jiff-now-wasi.atz; the WASI one a command run by wasmtime);
- js: a node app (jiff-js.atz) writing it with `process.stdout.write`."""

from .. import target_mb as tm
from ..eco_mb import p
from ..registry import TRIPLE_LINUX, TRIPLE_WASI
from ..root_mode import APP, platform_let, root_mode_finish
from . import kit_native

# The now area of each hosted triple.
NOW_FILES = {TRIPLE_LINUX: "jiff-now-linux.atz", TRIPLE_WASI: "jiff-now-wasi.atz"}


def _native(e, now_file):
    lib = kit_native.LIB
    v = e.v

    def lo(name):
        return e.lower(v(name))

    def jl(name):
        return e.lower(e.fld(v("jiff"), name))

    def t(name):
        return e.lower(e.fld(v("lib"), name))

    setup = [e.let("lib", e.import_local("lib", lib)), e.let("m", e.call(e.fld(v("lib"), "new"), e.tup()))]
    entry_t = e.call(e.fld(v("lib"), "fn"), e.rec(p("params", e.tup()), p("ret", e.fld(v("lib"), "i32"))))
    setup.append(e.let("entry_t", entry_t))
    setup.append(e.let("t_pv", e.call(e.fld(v("lib"), "ptr"), e.fld(v("lib"), "void"))))
    setup.append(e.ret(e.rec(*[p(n, v(n)) for n in ["lib", "m", "entry_t", "t_pv"]])))
    # the target is the setup level's (one instance: the module `m` is made by it)
    x = [e.let("k", e.lower(e.mb.seq(setup)))]
    x.append(e.let("jiff", e.import_local("jiff", kit_native.FILE)))
    x.append(e.let("now", e.import_local("now", now_file)))
    for n in ["lib", "m", "entry_t", "t_pv"]:
        x.append(e.let(n, e.fld(v("k"), n)))
    report = [
        e.let("out", e.call(jl("bytes_new"), e.tup())),
        e.call(e.lower(e.fld(v("now"), "system_report")), e.mb.as_(v("out"), jl("bytes_mut"))),
    ]
    data = e.fld(e.call_m(v("out"), "slice", e.tup()), "data")
    x.append(e.let("c", e.import_local("libc", "libc-hosted.atz")))
    written = e.call(
        e.lower(e.fld(v("c"), "write")),
        e.tup(
            e.mb.as_(e.n(1), t("i32")),
            tm.conv(e, t("ptr_cast"), data, lo("t_pv")),
            e.fld(v("out"), "len"),
        ),
    )
    stmts = [e.ret(e.mb.labeled("main", e.seq(*report, written, e.mb.return_to("main", e.mb.as_(e.n(0), t("i32"))))))]
    x.append(platform_let(e))
    x.append(
        e.call(
            e.fld(e.v("platform"), "main_fn"),
            e.rec(
                p("mod", v("m")),
                p("params", e.tup()),
                p("ty", v("entry_t")),
                p("body", e.stage(e.seq(*stmts))),
            ),
        )
    )
    x.append(root_mode_finish(APP, e, e.v("platform"), v("m")))
    return x


def _js(e, now_file):
    v = e.v
    js = lambda name: e.fld(v("js"), name)  # noqa: E731
    x = [e.let("js", e.import_local("js", "js-es2020.atz")), e.let("jiff", e.import_local("jiff", now_file))]
    x.append(e.let("m", e.call(js("new"), e.tup())))
    write_t = e.call(js("fn"), e.rec(p("params", e.tup(js("string"))), p("ret", js("void"))))
    x.append(e.let("write", e.call(js("global_fn"), e.rec(p("name", e.s("process.stdout.write")), p("ty", write_t)))))
    body = e.call(e.lower(v("write")), e.call(e.lower(e.fld(v("jiff"), "system_report")), e.tup()))
    x.append(tm.module_must(e, e.call_m(v("m"), "run", e.stage(e.seq(body)))))
    x.append(e.let("out", tm.module_must(e, e.call_m(v("m"), "render", e.rec(p("frames", e.s("frames.json")))))))
    x.append(
        e.ret(
            e.call(
                e.mb.builtin("app"),
                e.rec(
                    p("executor", e.opt_some(e.mb.types_string(), e.s("node"))),
                    p("bytes", e.call(e.mb.eval_str_utf8(), e.fld(v("out"), "js"))),
                ),
            )
        )
    )
    return x


def module(e, kit):
    if kit == "js":
        return _js(e, "jiff-js.atz")
    return _native(e, NOW_FILES[e.triple])
