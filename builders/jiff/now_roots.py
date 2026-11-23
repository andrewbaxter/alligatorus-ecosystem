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
from ..eco_mb import entry
from ..registry import TRIPLE_LINUX, TRIPLE_WASI
from ..root_mode import APP, platform_let, root_mode_finish
from . import kit_native

# The now area of each hosted triple.
NOW_FILES = {TRIPLE_LINUX: "jiff-now-linux.atz", TRIPLE_WASI: "jiff-now-wasi.atz"}


def _native(builder, now_file):
    lib = kit_native.LIB
    v = builder.use

    def lo(name):
        return builder.lower(v(name))

    def jl(name):
        return builder.lower(builder.field(v("jiff"), name))

    def t(name):
        return builder.lower(builder.field(v("lib"), name))

    setup = [
        builder.let("lib", builder.import_local("lib", lib)),
        builder.let("m", builder.call(builder.field(v("lib"), "new"), builder.tuple())),
    ]
    entry_t = builder.call(
        builder.field(v("lib"), "fn"),
        builder.record(entry("params", builder.tuple()), entry("ret", builder.field(v("lib"), "i32"))),
    )
    setup.append(builder.let("entry_t", entry_t))
    setup.append(builder.let("t_pv", builder.call(builder.field(v("lib"), "ptr"), builder.field(v("lib"), "void"))))
    setup.append(builder.return_(builder.record(*[entry(n, v(n)) for n in ["lib", "m", "entry_t", "t_pv"]])))
    # the target is the setup level's (one instance: the module `m` is made by it)
    x = [builder.let("k", builder.lower(builder.module_builder.sequence(setup)))]
    x.append(builder.let("jiff", builder.import_local("jiff", kit_native.FILE)))
    x.append(builder.let("now", builder.import_local("now", now_file)))
    for n in ["lib", "m", "entry_t", "t_pv"]:
        x.append(builder.let(n, builder.field(v("k"), n)))
    report = [
        builder.let("out", builder.call(jl("bytes_new"), builder.tuple())),
        builder.call(
            builder.lower(builder.field(v("now"), "system_report")),
            builder.module_builder.as_(v("out"), jl("bytes_mut")),
        ),
    ]
    data = builder.field(builder.call_method(v("out"), "slice", builder.tuple()), "data")
    x.append(builder.let("c", builder.import_local("libc", "libc-hosted.atz")))
    written = builder.call(
        builder.lower(builder.field(v("c"), "write")),
        builder.tuple(
            builder.module_builder.as_(builder.number(1), t("i32")),
            tm.convert(builder, t("ptr_cast"), data, lo("t_pv")),
            builder.field(v("out"), "len"),
        ),
    )
    stmts = [
        builder.return_(
            builder.module_builder.labeled(
                "main",
                builder.sequence(
                    *report,
                    written,
                    builder.module_builder.return_to("main", builder.module_builder.as_(builder.number(0), t("i32")))
                ),
            )
        )
    ]
    x.append(platform_let(builder))
    x.append(
        builder.call(
            builder.field(builder.use("platform"), "main_fn"),
            builder.record(
                entry("mod", v("m")),
                entry("params", builder.tuple()),
                entry("ty", v("entry_t")),
                entry("body", builder.stage(builder.sequence(*stmts))),
            ),
        )
    )
    x.append(root_mode_finish(APP, builder, builder.use("platform"), v("m")))
    return x


def _js(builder, now_file):
    v = builder.use
    js = lambda name: builder.field(v("js"), name)  # noqa: E731
    x = [
        builder.let("js", builder.import_local("js", "js-es2020.atz")),
        builder.let("jiff", builder.import_local("jiff", now_file)),
    ]
    x.append(builder.let("m", builder.call(js("new"), builder.tuple())))
    write_t = builder.call(
        js("fn"), builder.record(entry("params", builder.tuple(js("string"))), entry("ret", js("void")))
    )
    x.append(
        builder.let(
            "write",
            builder.call(
                js("global_fn"),
                builder.record(entry("name", builder.string("process.stdout.write")), entry("ty", write_t)),
            ),
        )
    )
    body = builder.call(
        builder.lower(v("write")),
        builder.call(builder.lower(builder.field(v("jiff"), "system_report")), builder.tuple()),
    )
    x.append(tm.module_must(builder, builder.call_method(v("m"), "run", builder.stage(builder.sequence(body)))))
    x.append(
        builder.let(
            "out",
            tm.module_must(
                builder,
                builder.call_method(v("m"), "render", builder.record(entry("frames", builder.string("frames.json")))),
            ),
        )
    )
    x.append(
        builder.return_(
            builder.call(
                builder.module_builder.builtin("app"),
                builder.record(
                    entry(
                        "executor", builder.option_some(builder.module_builder.types_string(), builder.string("node"))
                    ),
                    entry("bytes", builder.call(builder.module_builder.eval_str_utf8(), builder.field(v("out"), "js"))),
                ),
            )
        )
    )
    return x


def module(builder, kit):
    if kit == "js":
        return _js(builder, "jiff-js.atz")
    return _native(builder, NOW_FILES[builder.triple])
