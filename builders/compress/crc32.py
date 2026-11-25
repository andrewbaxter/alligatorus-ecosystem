"""crc32.atz: CRC-32 (the zip and PNG polynomial, 0xEDB88320 reflected) on the dynamic target.

`crc32(bytes)` -> uint over a `list(ubyte)`: a 256-entry table made once at the module level, the register
starting and ending inverted. Zip archives (jvm_jar.atz, zip_read.atz) check and write it."""

from ..model.inarybay_shorthands import Library
from ..target_builder import integer_constant, set_function

FILE = "crc32.atz"
QUAL = "crc32"


def module(builder):
    top = [builder.let("definer", builder.define()), builder.option_type_let()]
    L = Library(builder, QUAL, "crc32")
    long_t, int_t = L.long_type(), L.int_type()
    ui = builder.module_builder.builtin("types", "uint")
    n = lambda x: integer_constant(builder, x, L.long_type)  # noqa: E731
    top.append(builder.let("crc_table", builder.list_new(long_t)))
    top.append(
        L.for_range(
            "__ct",
            "__i",
            builder.int_of(256),
            builder.let("__c", builder.call_method(builder.use("__i"), "wrap", long_t)),
            L.for_range(
                "__cb",
                "__k",
                builder.int_of(8),
                builder.module_builder.set(
                    builder.use("__c"),
                    builder.if_else(
                        builder.equal(builder.module_builder.operator_and(builder.use("__c"), n(1)), n(0)),
                        builder.module_builder.operator_ushr(builder.use("__c"), n(1)),
                        builder.module_builder.operator_xor(
                            builder.module_builder.operator_ushr(builder.use("__c"), n(1)), n(0xEDB88320)
                        ),
                    ),
                ),
            ),
            builder.push(builder.use("crc_table"), builder.use("__c")),
        )
    )
    set_function(
        builder,
        top,
        QUAL,
        "crc32",
        L.ubytes_type(),
        ui,
        builder.sequence(
            builder.let("__c", n(0xFFFFFFFF)),
            builder.foreach(
                builder.use("arg"),
                "__b",
                builder.module_builder.set(
                    builder.use("__c"),
                    builder.module_builder.operator_xor(
                        builder.module_builder.operator_ushr(builder.use("__c"), n(8)),
                        builder.call_method(
                            builder.lower(builder.use("crc_table")),
                            "get",
                            builder.call_method(
                                builder.module_builder.operator_and(
                                    builder.module_builder.operator_xor(
                                        builder.use("__c"), builder.call_method(builder.use("__b"), "wrap", long_t)
                                    ),
                                    n(0xFF),
                                ),
                                "wrap",
                                int_t,
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.call_method(builder.module_builder.operator_xor(builder.use("__c"), n(0xFFFFFFFF)), "wrap", ui)
            ),
        ),
    )
    top.append(builder.finish(builder.use("definer")))
    top.append(builder.return_(builder.record(builder.entry("crc32", builder.use("crc32")))))
    return top
