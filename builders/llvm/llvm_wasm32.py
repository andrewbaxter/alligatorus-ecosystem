"""llvm-wasm32.atz: the llvm target's wasm32 extension, what LLVM IR offers on wasm32 only, over the target built for
wasm32 (llvm-ir-22-wasm32.atz). A module using it imports it beside the target; registry.py builds it for wasm32
only, so a module built for another triple cannot import it.

- `import_function({module, name, type})`: a function the host provides (a wasm import: `name` of the host module
  `module`), an extern under the symbol `"<module>.<name>"` whose declaration carries the import's attributes
  (`wasm-import-module`, `wasm-import-name`); the render of a module using it carries the `other` metadata `{type:
  "wasm-import", value: {module, name}}` once, the host functions the module's host must provide (`host_imports`).
  `import_type` is the type its empty value is (a const function, for a library building imports in host code;
  `host_import_type` the host function under it).
- `export_host_function`: the target's `export_function` also exported to the host under its name (`wasm-export-name`).
  An aggregate parameter or result passes as the module's ABI has it (platform-browser.atz compiles the whole module
  under the multivalue ABI: an aggregate result is several wasm results).
- `host_imports(meta)`: the `{module, name}` of each import a render's metadata names, in the render's order, each
  once as the render has it (it dedupes nothing).
- `memory_size` and `memory_grow`: the linear memory's size and its growth (`memory.size`, `memory.grow`), LLVM's wasm
  intrinsics as externs: `memory_size(mem)` the size of the memory `mem` (an `i32` constant, 0 for the module's one)
  in 64 KiB pages, `memory_grow((mem, pages))` grows it by `pages` and yields the size before, or -1 when it cannot
  grow (both `isize`)."""

from ..core import meta
from ..source_builder import entry
from .. import target_builder
from ..target_builder import argument, string_type, eval_type

FILE = "llvm-wasm32.atz"
# the `other` metadata type of an import
IMPORT_METADATA_TYPE = "wasm-import"


def _import_type(builder):
    return builder.record(
        entry("module", string_type(builder)), entry("name", string_type(builder)), entry("type", eval_type(builder))
    )


def _host_import_type(builder):
    return builder.record(entry("module", string_type(builder)), entry("name", string_type(builder)))


def module(builder):
    def lowered(*path):
        return builder.lower(builder.field(builder.use(path[0]), *path[1:]))

    statements = [
        builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")),
        builder.let("meta", builder.import_local("meta", meta.FILE)),
        builder.let("definer", builder.define()),
        builder.option_type_let(),
    ]
    import_metadata = builder.record(
        entry("type", builder.string_constant(IMPORT_METADATA_TYPE)),
        entry(
            "value",
            builder.call(
                lowered("meta", "map"),
                builder.map_new(
                    string_type(builder),
                    lowered("meta", "value_type"),
                    entry("module", builder.call(lowered("meta", "str"), argument(builder, "module"))),
                    entry("name", builder.call(lowered("meta", "str"), argument(builder, "name"))),
                ),
            ),
        ),
    )
    target_builder.function_definition(
        builder, statements, "llvm_wasm32", "c_import_type", _import_type(builder), eval_type(builder)
    )
    target_builder.function_implementation(
        builder,
        statements,
        "c_import_type",
        target_builder.body(
            builder,
            builder.return_(
                builder.call(
                    lowered("llvm", "host_extern_type"),
                    builder.record(
                        # quoted: an import's name may hold characters a bare symbol cannot (`Node.textContent=`)
                        entry(
                            "name",
                            builder.concatenate(
                                builder.string('"'),
                                argument(builder, "module"),
                                builder.string("."),
                                argument(builder, "name"),
                                builder.string('"'),
                            ),
                        ),
                        entry("type", argument(builder, "type")),
                        entry("libraries", builder.list_new(string_type(builder))),
                        entry(
                            "attributes",
                            builder.concatenate(
                                builder.string(' "wasm-import-module"="'),
                                argument(builder, "module"),
                                builder.string('" "wasm-import-name"="'),
                                argument(builder, "name"),
                                builder.string('"'),
                            ),
                        ),
                        entry("meta", builder.list_new(lowered("llvm", "metadata_other_type"), import_metadata)),
                    ),
                )
            ),
        ),
    )
    target_builder.const_factory(
        builder,
        statements,
        "import_type_definition",
        "llvm_wasm32.import_t",
        builder.use("c_import_type"),
        ("record", [("module", "string"), ("name", "string"), ("type", "type")]),
        result="type",
    )
    target_builder.function_definition(
        builder,
        statements,
        "llvm_wasm32",
        "import_function",
        _import_type(builder),
        builder.module_builder.eval_value(),
    )
    target_builder.function_implementation(
        builder,
        statements,
        "import_function",
        target_builder.body(
            builder,
            builder.return_(
                builder.call(
                    builder.module_builder.eval_lower_empty(),
                    builder.call(builder.lower(builder.use("c_import_type")), builder.use("arg")),
                )
            ),
        ),
    )
    function_fields = [
        entry("module", builder.field(builder.use("llvm"), "module_type")),
        entry("name", string_type(builder)),
        entry("parameters", builder.list_type(string_type(builder))),
        entry("type", eval_type(builder)),
        entry("body", builder.module_builder.types_expr()),
    ]
    target_builder.function_definition(
        builder,
        statements,
        "llvm_wasm32",
        "export_host_function",
        builder.record(*function_fields),
        builder.module_builder.eval_value(),
    )
    target_builder.function_module_throws(builder, "export_host_function")
    target_builder.function_implementation(
        builder,
        statements,
        "export_host_function",
        target_builder.body(
            builder,
            builder.return_(
                builder.call(
                    lowered("llvm", "export_attributes_function"),
                    builder.record(
                        *[entry(key, argument(builder, key)) for key, _ in function_fields],
                        entry(
                            "attributes",
                            builder.concatenate(
                                builder.string('"wasm-export-name"="'), argument(builder, "name"), builder.string('"')
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    # `host_imports(meta)`: the imports among a render's metadata (the module made each one's value a map of two
    # strings)
    malformed = builder.module_builder.panic(builder.string("llvm_wasm32: malformed import metadata"))

    def text(key):
        return builder.match_of(
            builder.call_method(builder.use("metadata_map"), "get", builder.string(key)),
            "text_value",
            malformed,
            ("str", builder.use("text_value")),
        )

    target_builder.function_definition(
        builder,
        statements,
        "llvm_wasm32",
        "host_imports",
        builder.list_type(builder.field(builder.use("llvm"), "metadata_type")),
        builder.list_type(_host_import_type(builder)),
    )
    target_builder.function_implementation(
        builder,
        statements,
        "host_imports",
        builder.sequence(
            builder.let("out", builder.list_new(builder.lower(_host_import_type(builder)))),
            builder.foreach(
                builder.use("arg"),
                "metadata",
                builder.match_of(
                    builder.call_method_no_argument(builder.use("metadata"), "kind"),
                    "metadata_kind",
                    builder.sequence(),
                    (
                        "other",
                        builder.if_only(
                            builder.equal(
                                builder.field(builder.use("metadata_kind"), "type"),
                                builder.string(IMPORT_METADATA_TYPE),
                            ),
                            builder.match_of(
                                builder.field(builder.use("metadata_kind"), "value"),
                                "metadata_map",
                                malformed,
                                (
                                    "map",
                                    target_builder.push(
                                        builder,
                                        builder.use("out"),
                                        builder.record(entry("module", text("module")), entry("name", text("name"))),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    # the memory intrinsics (llvm.wasm.memory.*.i32: wasm32's memory is addressed by 32-bit offsets)
    isize = builder.field(builder.use("llvm"), "isize")
    for name, parameters in [
        ("memory_size", [builder.field(builder.use("llvm"), "i32")]),
        ("memory_grow", [builder.field(builder.use("llvm"), "i32"), isize]),
    ]:
        function_type = builder.call(
            builder.field(builder.use("llvm"), "function"),
            builder.record(entry("parameters", builder.tuple(*parameters)), entry("return_type", isize)),
        )
        statements.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "extern_function"),
                    builder.record(
                        entry("name", builder.string("llvm.wasm." + name.replace("_", ".") + ".i32")),
                        entry("type", function_type),
                        entry("libraries", builder.tuple()),
                    ),
                ),
            )
        )
    statements.append(builder.finish(builder.use("definer")))
    statements.append(
        builder.return_(
            builder.record(
                entry("import_type", builder.field(builder.use("import_type_definition"), "func")),
                entry("host_import_type", builder.use("c_import_type")),
                entry("import_function", builder.use("import_function")),
                entry("export_host_function", builder.use("export_host_function")),
                entry("host_imports", builder.use("host_imports")),
                entry("memory_size", builder.use("memory_size")),
                entry("memory_grow", builder.use("memory_grow")),
            )
        )
    )
    return statements
