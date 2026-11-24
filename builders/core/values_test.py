"""values-test.atz: `values.hash` checked, in the program itself, against the published SipHash-1-3 test vector
(Rust's library/coretests/tests/hash/sip.rs: key 00..0f, message 00..07 -> 0x369095118d299a8e). The llvm app seeds the
module's SipHash key block (`module.siphash_key()`) with that key, hashes the message as an i64 and exits with 0 when
the hash equals the vector's low 32 bits, else 1 (values-test-ir.atz logs the rendered IR instead).
"""

from .. import target_builder

from ..root_mode import APP, platform_let, root_mode_finish

KEY = [(0x07060504, 0x03020100), (0x0F0E0D0C, 0x0B0A0908)]
MESSAGE = (0x07060504, 0x03020100)
EXPECTED = 0x8D299A8E - (1 << 32)  # the vector's low 32 bits as a signed i32


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def _check(builder, hash_expr):
    """1 when the hash misses the vector, else 0 (an i32)."""
    return builder.if_else(
        builder.equal(hash_expr, builder.number(EXPECTED)),
        builder.module_builder.as_(builder.number(0), _lower_use(builder, "type_i32")),
        builder.module_builder.as_(builder.number(1), _lower_use(builder, "type_i32")),
    )


def _i64(builder, high, low):
    """A 64-bit constant from two 32-bit halves (host numbers are doubles)."""
    return builder.module_builder.operator_or(
        builder.module_builder.operator_shl(
            builder.module_builder.as_(builder.number(high), _lower_use(builder, "type_i64")), builder.number(32)
        ),
        builder.module_builder.as_(builder.number(low), _lower_use(builder, "type_i64")),
    )


def _seed_and_hash(builder, hash_function):
    def key_cell(i):
        return target_builder.pointer_at(
            builder,
            target_builder.convert(
                builder,
                _lower_use(builder, "pointer_cast"),
                builder.call(_lower_use(builder, "key"), builder.tuple()),
                _lower_use(builder, "type_pointer_i64"),
            ),
            builder.number(i),
        )

    return [
        builder.module_builder.set(key_cell(0), _i64(builder, *KEY[0])),
        builder.module_builder.set(key_cell(1), _i64(builder, *KEY[1])),
        builder.let("status", _check(builder, builder.call(hash_function, _i64(builder, *MESSAGE)))),
    ]


def module(builder, mode=APP):
    top = []
    top.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    top.append(builder.let("llvm_module", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
    llvm = builder.use("llvm")
    for type_name in ["i32", "i64"]:
        top.append(builder.let("type_" + type_name, builder.field(llvm, type_name)))
    top.append(
        builder.let(
            "main_function_type",
            builder.call(
                builder.field(llvm, "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple()), builder.entry("return_type", builder.use("type_i32"))
                ),
            ),
        )
    )
    top.append(builder.let("values", builder.import_local("values", "values.atz")))
    top.append(builder.let("type_pointer_i64", builder.call(builder.field(llvm, "pointer"), builder.use("type_i64"))))
    top.append(builder.let("pointer_cast", builder.field(llvm, "pointer_cast")))
    # The module's own key block (an alloc dependency is its instance, so a block of the same name would be another).
    top.append(builder.let("key", builder.call_method(builder.use("llvm_module"), "siphash_key", builder.tuple())))
    hash_function = builder.lower(builder.field(builder.use("values"), "hash"))
    body = builder.sequence(*_seed_and_hash(builder, hash_function), builder.return_(builder.use("status")))
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    builder.entry("module", builder.use("llvm_module")),
                    builder.entry("parameters", builder.tuple()),
                    builder.entry("type", builder.use("main_function_type")),
                    builder.entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(mode, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
