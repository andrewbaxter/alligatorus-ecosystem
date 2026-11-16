"""aargvark-test.atz: syntaxes finished at compile time (the dynamic target): the shared ones' derived models and
root help logged (tests/aargvark/aargvark-test.att compares the log); with a case name, one syntax `finish` (or the
builder) must reject (tests/aargvark/aargvark-err-<case>.att: the build fails)."""

from ..eco_mb import p
from . import aargvark, fixture


def _entry_lines(e, entries, indent):
    return e.foreach(
        entries,
        "__en",
        e.call(
            e.mb.log(),
            e.cat(
                e.s(indent),
                e.fld(e.v("__en"), "name"),
                e.s(" "),
                e.fld(e.v("__en"), "shape"),
                e.s(" -- "),
                e.fld(e.v("__en"), "description"),
                e.match_of(
                    e.fld(e.v("__en"), "origin"),
                    "__o",
                    None,
                    p("some", e.cat(e.s(" (from "), e.v("__o"), e.s(")"))),
                    p("none", e.cat(e.s(""))),
                ),
            ),
        ),
    )


def _log_help(e, top, level):
    """The level's help as lines: the usage, the entries, the subcommands with their patterns, the sections."""
    help_ = e.call_m0(e.call_m(e.v("spec"), "site", e.v(level)), "help")
    top.append(e.call(e.mb.log(), e.fld(help_, "usage")))
    top.append(_entry_lines(e, e.fld(help_, "entries"), "  "))
    top.append(
        e.foreach(
            e.fld(help_, "children"),
            "__ch",
            e.call(
                e.mb.log(), e.cat(e.s("  child "), e.fld(e.v("__ch"), "name"), e.s(" "), e.fld(e.v("__ch"), "pattern"))
            ),
        )
    )
    top.append(
        e.foreach(
            e.fld(help_, "sections"),
            "__sc",
            e.seq(
                e.call(
                    e.mb.log(),
                    e.cat(e.s("  section "), e.fld(e.v("__sc"), "name"), e.s(": "), e.fld(e.v("__sc"), "pattern")),
                ),
                _entry_lines(e, e.fld(e.v("__sc"), "entries"), "    "),
            ),
        )
    )


def module(e, case=None):
    top = [
        e.let("ag", e.import_local("ag", aargvark.FILE)),
    ]
    if case is not None:
        fixture.REJECTED[case](fixture.Syn(e, top))
        return top
    for build, levels in [
        (fixture.ultrathon, ["top", "stop"]),
        (fixture.tool, ["top", "draw", "point", "files"]),
        (fixture.chat, ["top", "msg"]),
    ]:
        build(e, top)
        top.append(e.call(e.mb.log(), e.call(e.fld(e.v("ag"), "decls_text"), e.call_m0(e.v("spec"), "decls"))))
        for level in levels:
            _log_help(e, top, level)
    return top
