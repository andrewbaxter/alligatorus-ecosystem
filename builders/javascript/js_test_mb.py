"""Helpers shared by the js test apps (js-loop-test, js-reference-test)."""


def log_num(e, label, n):
    """Logs `label n` (`n` a number) through the level's `log` (console.log) and `str` (String) imports."""
    return e.call(
        e.lower(e.v("log")),
        e.mb.operator_add(
            e.mb.as_(e.s(label + " "), e.lower(e.fld(e.v("js"), "string"))), e.call(e.lower(e.v("str")), n)
        ),
    )
