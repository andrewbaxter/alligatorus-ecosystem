"""jiff-dynamic-bench-tzdb-<n>.atz: `time_zone_get` of one name `n` times as the module compiles (dynamic), the
per-lookup cost of the bundled database (tzdb.py) being the build time over `n`; a failed lookup panics.

A manual benchmark, outside the test suite (no assertion but the lookups'): from the ecosystem root, time the builds
of the registered sizes (1, 2001, 20001) and compare (cache kept, the first build of each warms it):

    python3 -m builders jiff-dynamic-bench-tzdb-1.atz jiff-dynamic-bench-tzdb-20001.atz
    time at build code/jiff/jiff-dynamic-bench-tzdb-1.atz
    time at build code/jiff/jiff-dynamic-bench-tzdb-20001.atz"""

from . import kit_dynamic

NAME = "America/New_York"


def module(builder, count):
    """The module: `n` lookups of `NAME` (a public function takes a text as a string; the loop counts a `long`, as
    kit_dynamic.bytes_loop)."""
    module_builder = builder.module_builder
    jiff_function = lambda name: builder.field(builder.use("jiff"), name)  # noqa: E731
    lookup = builder.match_of(
        builder.call(jiff_function("time_zone_get"), builder.use("name")),
        "tz",
        None,
        builder.entry("ok", builder.module_builder.as_(builder.boolean(True), module_builder.types_bool())),
        builder.entry("err", module_builder.panic(builder.string("jiff bench: the lookup failed"))),
    )
    return [
        builder.let("jiff", builder.import_local("jiff", kit_dynamic.FILE)),
        builder.let("name", builder.string(NAME)),
        builder.let("i", builder.module_builder.as_(builder.number(0), module_builder.types_long())),
        kit_dynamic.bytes_loop(
            builder,
            "bench",
            "i",
            lambda: builder.module_builder.as_(builder.number(count), module_builder.types_long()),
            lookup,
        ),
    ]
