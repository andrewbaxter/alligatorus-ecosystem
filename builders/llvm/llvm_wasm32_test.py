"""llvm_wasm32_test.atz: an llvm app for wasm32 (a WASI command) exercising the wasm32 extension's own surface
(llvm_wasm32.atz) beside the target's: `memory_size` and `memory_grow` (the linear memory grows by one 64 KiB page:
the growth yields the size before, the size after is one more, and the new page holds a store), `export_host_function`
with an aggregate result (a record of two i32s, called from `main`; the module exports it to the host under its name,
which tests/llvm/llvm_wasm32_test_exports.sh checks on the built module beside the indirect call's `call_indirect`), and
an indirect call through the function table (a function's pointer stored in a global, read back and called under its
function type: wasm's `call_indirect`). The app exits with the number of failed checks (7)."""

from .. import target_builder
from .app import AppTest
from .kit import Kit

PAGE = 65536
PAIR = (3, 4)
ADDENDS = (5, 7)


def module(builder):
    app = AppTest(builder)
    kit = Kit(builder)
    use = builder.use
    lower_use = app.lower_use
    app.let("wasm32", builder.import_local("wasm32", "llvm_wasm32.atz"))
    for primitive in ["void", "isize"]:
        app.primitive(primitive)
    app.pointer_type("type_pointer_void", "type_void")
    app.pointer_type("type_pointer_i32", "type_i32")
    app.let("pair_type", kit.record_type([("a", "type_i32"), ("b", "type_i32")]))
    app.function_type("pair_function_type", [], "pair_type")
    app.function_type("add_function_type", ["type_i32", "type_i32"], "type_i32")
    app.block("slot", "type_pointer_void")
    check = app.top_start()
    # the exported function with the aggregate result
    app.top.append(
        builder.let(
            "pair_of",
            builder.call(
                builder.field(use("wasm32"), "export_host_function"),
                builder.record(
                    builder.entry("module", use("llvm_module")),
                    builder.entry("name", builder.string("pair_of")),
                    builder.entry("parameters", builder.list_new(builder.module_builder.types_string())),
                    builder.entry("type", use("pair_function_type")),
                    builder.entry(
                        "body",
                        builder.stage(
                            builder.sequence(
                                builder.return_(kit.make("pair_type", a=kit.i32(PAIR[0]), b=kit.i32(PAIR[1])))
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    app.function(
        "add",
        ["left", "right"],
        "add_function_type",
        builder.sequence(builder.return_(kit.add(use("left"), use("right")))),
    )

    def memory_call(name, *arguments):
        return builder.call(
            builder.lower(builder.field(use("wasm32"), name)),
            arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        )

    checks = [
        builder.let("pair", builder.call(lower_use("pair_of"), builder.tuple())),
        check(builder.equal(builder.field(use("pair"), "a"), builder.number(PAIR[0]))),
        check(builder.equal(builder.field(use("pair"), "b"), builder.number(PAIR[1]))),
        # the function's pointer through memory, called under its type
        kit.set(kit.at(kit.global_pointer("slot")), kit.function_pointer("add")),
        builder.let(
            "added",
            builder.call(
                kit.function_of(kit.at(kit.global_pointer("slot")), "add_function_type"),
                builder.tuple(kit.i32(ADDENDS[0]), kit.i32(ADDENDS[1])),
            ),
        ),
        check(builder.equal(use("added"), builder.number(sum(ADDENDS)))),
        # one page more: the growth yields the size before, the new page is addressable
        builder.let("before", memory_call("memory_size", kit.i32(0))),
        builder.let("grown", memory_call("memory_grow", kit.i32(0), kit.number(1, "type_isize"))),
        check(builder.equal(use("grown"), use("before"))),
        check(builder.equal(memory_call("memory_size", kit.i32(0)), kit.add(use("before"), builder.number(1)))),
        builder.let(
            "fresh",
            target_builder.convert(
                builder,
                kit.lower_field("llvm", "integer_to_pointer"),
                kit.multiply(use("before"), builder.number(PAGE)),
                lower_use("type_pointer_i32"),
            ),
        ),
        kit.set(kit.at(use("fresh")), kit.i32(42)),
        check(builder.equal(kit.at(use("fresh")), builder.number(42))),
        check(kit.greater_equal(use("grown"), builder.number(0))),
    ]
    return app.finish(checks)
