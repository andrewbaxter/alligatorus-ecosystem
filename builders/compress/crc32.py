"""crc32.atz: CRC-32 (the zip and PNG polynomial, 0xEDB88320 reflected) on the dynamic target.

`crc32(bytes)` -> uint over a `list(ubyte)`: a 256-entry table made once at the module level, the register
starting and ending inverted. Zip archives (jvm-jar.atz, zip-read.atz) check and write it."""

from ..model.iby import Lib
from ..target_mb import int_const, set_func

FILE = "crc32.atz"
QUAL = "crc32"


def module(e):
    top = [e.let("d", e.define()), e.option_type_let()]
    L = Lib(e, QUAL, "crc32")
    long_t, int_t = L.long_t(), L.int_t()
    ui = e.mb.builtin("types", "uint")
    n = lambda x: int_const(e, x, L.long_t)  # noqa: E731
    top.append(e.let("crc_table", e.list_new(long_t)))
    top.append(
        L.for_range(
            "__ct",
            "__i",
            e.int_of(256),
            e.let("__c", e.call_m(e.v("__i"), "wrap", long_t)),
            L.for_range(
                "__cb",
                "__k",
                e.int_of(8),
                e.mb.set(
                    e.v("__c"),
                    e.if_else(
                        e.eq(e.mb.operator_and(e.v("__c"), n(1)), n(0)),
                        e.mb.operator_ushr(e.v("__c"), n(1)),
                        e.mb.operator_xor(e.mb.operator_ushr(e.v("__c"), n(1)), n(0xEDB88320)),
                    ),
                ),
            ),
            e.push(e.v("crc_table"), e.v("__c")),
        )
    )
    set_func(
        e,
        top,
        QUAL,
        "crc32",
        L.ubytes_t(),
        ui,
        e.seq(
            e.let("__c", n(0xFFFFFFFF)),
            e.foreach(
                e.v("arg"),
                "__b",
                e.mb.set(
                    e.v("__c"),
                    e.mb.operator_xor(
                        e.mb.operator_ushr(e.v("__c"), n(8)),
                        e.call_m(
                            e.lower(e.v("crc_table")),
                            "get",
                            e.call_m(
                                e.mb.operator_and(
                                    e.mb.operator_xor(e.v("__c"), e.call_m(e.v("__b"), "wrap", long_t)), n(0xFF)
                                ),
                                "wrap",
                                int_t,
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(e.call_m(e.mb.operator_xor(e.v("__c"), n(0xFFFFFFFF)), "wrap", ui)),
        ),
    )
    top.append(e.finish(e.v("d")))
    top.append(e.ret(e.rec(e.p("crc32", e.v("crc32")))))
    return top
