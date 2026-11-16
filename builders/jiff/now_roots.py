"""jiff-<target>-test-now.atz (wasm, llvm, js): the now area's check apps. Each prints `system_report`'s lines
(now.py: the platform's system time zone, clocks and `now`) to stdout and exits 0; tests/jiff/jiff-now.py runs the
built app under each `TZ` case and compares the lines with the oracle's (now.py `oracle_python`; the unset `TZ`
case's computed by the check on the machine it runs on).

- wasm: a wasi app whose `_start` writes the report with `fd_write`;
- llvm: a native app whose `main` writes it with libc's `write`;
- js: a node app writing it with `process.stdout.write`."""

from .. import target_mb as tm
from ..eco_mb import p
from ..root_mode import APP, root_mode_finish
from . import kit_js, kit_native


def _native(e, kind):
    lib = kit_native.LIBS[kind]
    v = e.v

    def lo(name):
        return e.lower(v(name))

    def jl(name):
        return e.lower(e.fld(v("jiff"), name))

    def t(name):
        return e.lower(e.fld(v("lib"), name))

    entry_ret = "void" if kind == "wasm" else "i32"
    setup = [e.let("lib", e.import_local("lib", lib)), e.let("m", e.call(e.fld(v("lib"), "new"), e.tup()))]
    entry_t = e.call(e.fld(v("lib"), "fn"), e.rec(p("params", e.tup()), p("ret", e.fld(v("lib"), entry_ret))))
    setup.append(e.let("entry_t", entry_t))
    setup.append(e.let("t_pv", e.call(e.fld(v("lib"), "ptr"), e.fld(v("lib"), "void"))))
    setup.append(e.let("t_u32_p", e.call(e.fld(v("lib"), "ptr"), e.fld(v("lib"), "u32"))))
    setup.append(e.ret(e.rec(*[p(n, v(n)) for n in ["m", "entry_t", "t_pv", "t_u32_p"]])))
    x = [e.let("lib", e.import_local("lib", lib)), e.let("jiff", e.import_local("jiff", kit_native.FILES[kind]))]
    x.append(e.let("k", e.lower(e.mb.seq(setup))))
    for n in ["m", "entry_t", "t_pv", "t_u32_p"]:
        x.append(e.let(n, e.fld(v("k"), n)))
    report = [
        e.let("out", e.mb.as_(e.call(jl("bytes_new"), e.tup()), jl("bytes_own"))),
        e.call(jl("system_report"), e.mb.as_(v("out"), jl("bytes_mut"))),
    ]
    data = e.fld(v("out"), "data")
    if kind == "wasm":
        x.append(e.let("wasi", e.import_local("wasi", "wasi-0.1.atz")))
        imported = e.rec(
            p("module", e.fld(v("wasi"), "module")), p("name", e.s("fd_write")), p("ty", e.fld(v("wasi"), "fd_write_t"))
        )
        x.append(e.let("fd_write", e.call(e.fld(v("lib"), "import_fn"), imported)))
        # the iovec (address, length) and the written count
        for name, size in [("iov", 8), ("nwritten", 4)]:
            block = e.rec(p("name", e.s(name)), p("size", e.n(size)))
            x.append(e.let(name, e.call(e.fld(v("lib"), "alloc_dep"), block)))
        cells = lambda: tm.conv(e, t("ptr_cast"), e.call(lo("iov"), e.tup()), lo("t_u32_p"))  # noqa: E731
        addr = tm.conv(e, t("ptr_to_int"), data, t("u32"))
        stmts = [
            *report,
            e.mb.set(tm.ptr_at(e, cells(), e.n(0)), addr),
            e.mb.set(tm.ptr_at(e, cells(), e.n(1)), e.call_m(e.fld(v("out"), "len"), "wrap", t("u32"))),
            e.call(
                lo("fd_write"),
                e.tup(
                    e.n(1),
                    tm.conv(e, t("ptr_cast"), e.call(lo("iov"), e.tup()), lo("t_pv")),
                    e.n(1),
                    tm.conv(e, t("ptr_cast"), e.call(lo("nwritten"), e.tup()), lo("t_u32_p")),
                ),
            ),
        ]
    else:
        x.append(e.let("c", e.import_local("libc", "libc-2.42.atz")))
        written = e.call(
            e.lower(e.fld(v("c"), "write")),
            e.tup(
                e.mb.as_(e.n(1), t("i32")),
                tm.conv(e, t("ptr_cast"), data, lo("t_pv")),
                e.call_m(e.fld(v("out"), "len"), "wrap", t("u64")),
            ),
        )
        stmts = [
            e.ret(e.mb.labeled("main", e.seq(*report, written, e.mb.return_to("main", e.mb.as_(e.n(0), t("i32"))))))
        ]
    x.append(
        e.call(
            e.fld(v("lib"), "export_fn"),
            e.rec(
                p("mod", v("m")),
                p("name", e.s("_start" if kind == "wasm" else "main")),
                p("params", e.tup()),
                p("ty", v("entry_t")),
                p("body", e.stage(e.seq(*stmts))),
            ),
        )
    )
    if kind == "wasm":
        x.append(e.ret(e.call(e.fld(v("lib"), "build"), tm.module_must(e, e.call_m0(v("m"), "render")))))
    else:
        x.append(root_mode_finish(APP, e, v("lib"), v("m")))
    return x


def _js(e):
    v = e.v
    js = lambda name: e.fld(v("js"), name)  # noqa: E731
    x = [e.let("js", e.import_local("js", "js-es2020.atz")), e.let("jiff", e.import_local("jiff", kit_js.FILE))]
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


def module(e, target):
    if target == "js":
        return _js(e)
    return _native(e, target)
