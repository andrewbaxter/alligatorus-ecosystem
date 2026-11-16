"""ansi.atz: ANSI terminal styling (SGR escape sequences, ECMA-48) as plain strings, for any target: the record's
strings are constants that a target's code lowers in like any other string, so a library styles its output without
depending on a terminal API.

The record:
- `reset`, `bold`, `dim`, `italic`, `underline`, `inverse`, `strike`: one attribute each (`reset` clears all);
- `fg` and `bg`: `{black, red, green, yellow, blue, magenta, cyan, white}` and their `bright_<color>` forms, the
  foreground and background colors;
- `sgr(codes)`: the sequence of a list of SGR parameter ints, `ESC [ p1 ; p2 ... m` (`sgr([1, 34])` is bold blue).

Whether to style at all (a terminal, `NO_COLOR`) is the environment's to decide, not this library's.
"""

from ..eco_mb import p
from ..target_mb import set_func

FILE = "ansi.atz"

ESC = "\x1b["
ATTRIBUTES = [("reset", 0), ("bold", 1), ("dim", 2), ("italic", 3), ("underline", 4), ("inverse", 7), ("strike", 9)]
COLORS = ["black", "red", "green", "yellow", "blue", "magenta", "cyan", "white"]


def sgr_text(*codes):
    """The SGR sequence of `codes` as a Python string (what the record's constants are)."""
    return ESC + ";".join(str(c) for c in codes) + "m"


def _colors(e, base, bright_base):
    return e.rec(
        *[p(name, e.s(sgr_text(base + i))) for i, name in enumerate(COLORS)],
        *[p("bright_" + name, e.s(sgr_text(bright_base + i))) for i, name in enumerate(COLORS)],
    )


def module(e):
    top = [e.let("d", e.define()), e.option_type_let()]
    set_func(
        e,
        top,
        "ansi",
        "sgr",
        e.list_type(e.mb.types_int()),
        e.mb.types_string(),
        e.seq(
            e.let("__ps", e.list_new(e.mb.types_string())),
            e.foreach(e.v("arg"), "__c", e.push(e.v("__ps"), e.to_str(e.v("__c")))),
            e.ret(e.cat(e.s(ESC), e.join(e.v("__ps"), ";"), e.s("m"))),
        ),
    )
    top.append(e.finish(e.v("d")))
    top.append(
        e.ret(
            e.rec(
                *[p(name, e.s(sgr_text(code))) for name, code in ATTRIBUTES],
                p("fg", _colors(e, 30, 90)),
                p("bg", _colors(e, 40, 100)),
                p("sgr", e.v("sgr")),
            )
        )
    )
    return top
