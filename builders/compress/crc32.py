"""crc32.atz: CRC-32 (the zip and PNG polynomial, 0xEDB88320 reflected) on the dynamic target.

`crc32(bytes)` -> uint over a `list(ubyte)`: a 256-entry table made once at the module level, the register
starting and ending inverted. Zip archives (jvm_jar.atz, zip_reader.atz) check and write it."""

from ..model.inarybay_shorthands import Library
from ..target_builder import integer_constant, set_function

FILE = "crc32.atz"
QUALIFIER = "crc32"


def module(builder):
    top = [builder.let("definer", builder.define()), builder.option_type_let()]
    library = Library(builder, QUALIFIER, "crc32")
    long_type, int_type = library.long_type(), library.int_type()
    uint_type = builder.module_builder.builtin("types", "uint")

    def long_constant(value):
        return integer_constant(builder, value, library.long_type)

    top.append(builder.let("crc_table", builder.list_new(long_type)))
    top.append(
        library.for_range(
            "__crc_table",
            "__i",
            builder.int_of(256),
            builder.let("__crc", builder.call_method(builder.use("__i"), "wrap", long_type)),
            library.for_range(
                "__crc_bits",
                "__bit",
                builder.int_of(8),
                builder.module_builder.set(
                    builder.use("__crc"),
                    builder.if_else(
                        builder.equal(
                            builder.module_builder.operator_and(builder.use("__crc"), long_constant(1)),
                            long_constant(0),
                        ),
                        builder.module_builder.operator_ushr(builder.use("__crc"), long_constant(1)),
                        builder.module_builder.operator_xor(
                            builder.module_builder.operator_ushr(builder.use("__crc"), long_constant(1)),
                            long_constant(0xEDB88320),
                        ),
                    ),
                ),
            ),
            builder.push(builder.use("crc_table"), builder.use("__crc")),
        )
    )
    set_function(
        builder,
        top,
        QUALIFIER,
        "crc32",
        library.ubytes_type(),
        uint_type,
        builder.sequence(
            builder.let("__crc", long_constant(0xFFFFFFFF)),
            builder.foreach(
                builder.use("arg"),
                "__byte",
                builder.module_builder.set(
                    builder.use("__crc"),
                    builder.module_builder.operator_xor(
                        builder.module_builder.operator_ushr(builder.use("__crc"), long_constant(8)),
                        builder.call_method(
                            builder.lower(builder.use("crc_table")),
                            "get",
                            builder.call_method(
                                builder.module_builder.operator_and(
                                    builder.module_builder.operator_xor(
                                        builder.use("__crc"),
                                        builder.call_method(builder.use("__byte"), "wrap", long_type),
                                    ),
                                    long_constant(0xFF),
                                ),
                                "wrap",
                                int_type,
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.call_method(
                    builder.module_builder.operator_xor(builder.use("__crc"), long_constant(0xFFFFFFFF)),
                    "wrap",
                    uint_type,
                )
            ),
        ),
    )
    top.append(builder.finish(builder.use("definer")))
    top.append(builder.return_(builder.record(builder.entry("crc32", builder.use("crc32")))))
    return top
