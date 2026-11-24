"""jiff-<kit>-test-now.atz (table.NOW_ROOTS: llvm, js): the now area's check apps. Each prints `system_report`'s
lines (now.py: the platform's system time zone, clocks and `now`) to stdout and exits 0; tests/jiff/jiff_now.py runs
the built app under each `TZ` case and compares the lines with the oracle's (now.py `oracle_python`; the unset `TZ`
case's computed by the check on the machine it runs on).

The module giving `system_report` is the platform's now area:

- llvm: an app whose `main` writes the report with libc's `write`, built for Linux and for WASI (registry.py: a file
  per triple, each importing the kit's build for it) over the triple's now area (`NOW_FILES`: jiff_now_linux.atz,
  jiff_now_wasi.atz; the WASI one a command run by wasmtime);
- js: a node app (jiff_js.atz) writing it with `process.stdout.write`."""

from .. import target_builder
from ..source_builder import entry
from ..registry import TRIPLE_LINUX, TRIPLE_WASI
from ..root_mode import APP, platform_let, root_mode_finish
from . import kit_native

# The now area of each hosted triple.
NOW_FILES = {TRIPLE_LINUX: "jiff_now_linux.atz", TRIPLE_WASI: "jiff_now_wasi.atz"}


def _native(builder, now_file):
    library = kit_native.LIB
    use = builder.use

    def lower_use(name):
        return builder.lower(use(name))

    def lower_jiff(name):
        return builder.lower(builder.field(use("jiff"), name))

    def library_type(name):
        return builder.lower(builder.field(use("library"), name))

    setup = [
        builder.let("library", builder.import_local("library", library)),
        builder.let("target_module", builder.call(builder.field(use("library"), "new"), builder.tuple())),
    ]
    entry_type = builder.call(
        builder.field(use("library"), "function"),
        builder.record(
            entry("parameters", builder.tuple()), entry("return_type", builder.field(use("library"), "i32"))
        ),
    )
    setup.append(builder.let("type_entry", entry_type))
    setup.append(
        builder.let(
            "type_void_pointer",
            builder.call(builder.field(use("library"), "pointer"), builder.field(use("library"), "void")),
        )
    )
    setup.append(
        builder.return_(
            builder.record(
                *[entry(name, use(name)) for name in ["library", "target_module", "type_entry", "type_void_pointer"]]
            )
        )
    )
    # the target is the setup level's (one instance: the module `target_module` is made by it)
    statements = [builder.let("setup", builder.lower(builder.module_builder.sequence(setup)))]
    statements.append(builder.let("jiff", builder.import_local("jiff", kit_native.FILE)))
    statements.append(builder.let("now", builder.import_local("now", now_file)))
    for name in ["library", "target_module", "type_entry", "type_void_pointer"]:
        statements.append(builder.let(name, builder.field(use("setup"), name)))
    report = [
        builder.let("out", builder.call(lower_jiff("byte_vector_new"), builder.tuple())),
        builder.call(
            builder.lower(builder.field(use("now"), "system_report")),
            builder.module_builder.as_(use("out"), lower_jiff("type_byte_vector_mutable")),
        ),
    ]
    data = builder.field(builder.call_method(use("out"), "slice", builder.tuple()), "data")
    statements.append(builder.let("libc", builder.import_local("libc", "libc_hosted.atz")))
    written = builder.call(
        builder.lower(builder.field(use("libc"), "write")),
        builder.tuple(
            builder.module_builder.as_(builder.number(1), library_type("i32")),
            target_builder.convert(builder, library_type("pointer_cast"), data, lower_use("type_void_pointer")),
            builder.field(use("out"), "len"),
        ),
    )
    main_statements = [
        builder.return_(
            builder.module_builder.labeled(
                "main",
                builder.sequence(
                    *report,
                    written,
                    builder.module_builder.return_to(
                        "main", builder.module_builder.as_(builder.number(0), library_type("i32"))
                    )
                ),
            )
        )
    ]
    statements.append(platform_let(builder))
    statements.append(
        builder.call(
            builder.field(builder.use("platform"), "main_function"),
            builder.record(
                entry("module", use("target_module")),
                entry("parameters", builder.tuple()),
                entry("type", use("type_entry")),
                entry("body", builder.stage(builder.sequence(*main_statements))),
            ),
        )
    )
    statements.append(root_mode_finish(APP, builder, builder.use("platform"), use("target_module")))
    return statements


def _js(builder, now_file):
    use = builder.use

    def js_field(name):
        return builder.field(use("js"), name)

    statements = [
        builder.let("js", builder.import_local("js", "js_es2020.atz")),
        builder.let("jiff", builder.import_local("jiff", now_file)),
    ]
    statements.append(builder.let("target_module", builder.call(js_field("new"), builder.tuple())))
    write_type = builder.call(
        js_field("function"),
        builder.record(entry("parameters", builder.tuple(js_field("string"))), entry("return_type", js_field("void"))),
    )
    statements.append(
        builder.let(
            "write",
            builder.call(
                js_field("global_function"),
                builder.record(entry("name", builder.string("process.stdout.write")), entry("type", write_type)),
            ),
        )
    )
    body = builder.call(
        builder.lower(use("write")),
        builder.call(builder.lower(builder.field(use("jiff"), "system_report")), builder.tuple()),
    )
    statements.append(
        target_builder.module_must(
            builder, builder.call_method(use("target_module"), "run", builder.stage(builder.sequence(body)))
        )
    )
    statements.append(
        builder.let(
            "out",
            target_builder.module_must(
                builder,
                builder.call_method(
                    use("target_module"), "render", builder.record(entry("frames", builder.string("frames.json")))
                ),
            ),
        )
    )
    statements.append(
        builder.return_(
            builder.call(
                builder.module_builder.builtin("app"),
                builder.record(
                    entry(
                        "executor", builder.option_some(builder.module_builder.types_string(), builder.string("node"))
                    ),
                    entry(
                        "bytes", builder.call(builder.module_builder.eval_str_utf8(), builder.field(use("out"), "js"))
                    ),
                ),
            )
        )
    )
    return statements


def module(builder, kit):
    if kit == "js":
        return _js(builder, "jiff_js.atz")
    return _native(builder, NOW_FILES[builder.triple])
