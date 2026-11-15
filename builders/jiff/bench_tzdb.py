"""jiff-dynamic-bench-tzdb-<n>.atz: `time_zone_get` of one name `n` times as the module compiles (dynamic), the
per-lookup cost of the bundled database (tzdb.py) being the build time over `n`; a failed lookup panics.

A manual benchmark, outside the test suite (no assertion but the lookups'): from the ecosystem root, time the builds
of the registered sizes (1, 2001, 20001) and compare (cache kept, the first build of each warms it):

    python3 -m builders jiff-dynamic-bench-tzdb-1.atz jiff-dynamic-bench-tzdb-20001.atz
    time at build code/jiff/jiff-dynamic-bench-tzdb-1.atz
    time at build code/jiff/jiff-dynamic-bench-tzdb-20001.atz"""

from . import kit_dynamic

NAME = "America/New_York"


def module(e, n):
    """The module: `n` lookups of `NAME` (a public function takes a text as a string; the loop counts a `long`, as
    kit_dynamic.bytes_loop)."""
    mb = e.mb
    fn = lambda name: e.fld(e.v("jiff"), name)  # noqa: E731
    lookup = e.match_of(
        e.call(fn("time_zone_get"), e.v("name")),
        "tz",
        None,
        e.p("ok", e.mb.as_(e.b(True), mb.types_bool())),
        e.p("err", mb.panic(e.s("jiff bench: the lookup failed"))),
    )
    return [
        e.let("jiff", e.import_local("jiff", kit_dynamic.FILE)),
        e.let("name", e.s(NAME)),
        e.let("i", e.mb.as_(e.n(0), mb.types_long())),
        kit_dynamic.bytes_loop(e, "bench", "i", lambda: e.mb.as_(e.n(n), mb.types_long()), lookup),
    ]
