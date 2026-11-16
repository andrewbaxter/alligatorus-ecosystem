"""ansi-test.atz: ansi.atz's strings logged with their escape char shown as `ESC` (tests/term/ansi-test.att compares
the log)."""

from . import ansi


def module(e):
    top = [e.let("ansi", e.import_local("ansi", ansi.FILE))]

    def shown(s):
        """`s` with the escape char (27) written `ESC`."""
        return e.mb.labeled(
            "__sh",
            e.seq(
                e.let("__out", e.list_new(e.mb.types_string())),
                e.foreach(
                    e.call(e.mb.eval_str_utf8(), s),
                    "__b",
                    e.if_else(
                        e.eq(e.mb.as_(e.v("__b"), e.mb.types_int()), e.int_of(27)),
                        e.push(e.v("__out"), e.s("ESC")),
                        e.push(
                            e.v("__out"),
                            e.match_of(
                                e.call(e.eval_builtin("str_from_utf8"), e.list_new(e.mb.types_byte(), e.v("__b"))),
                                "__s",
                                None,
                                e.p("some", e.v("__s")),
                                e.p("none", e.mb.panic(e.s("not UTF-8"))),
                            ),
                        ),
                    ),
                ),
                e.mb.return_to("__sh", e.join(e.v("__out"), "")),
            ),
        )

    def log(label, s):
        top.append(e.call(e.mb.log(), e.cat(e.s(label + " "), shown(s))))

    for name, _ in ansi.ATTRIBUTES:
        log(name, e.fld(e.v("ansi"), name))
    for group in ["fg", "bg"]:
        for c in ["red", "bright_blue"]:
            log(group + "." + c, e.fld(e.v("ansi"), group, c))
    log("sgr", e.call(e.fld(e.v("ansi"), "sgr"), e.list_new(e.mb.types_int(), e.int_of(1), e.int_of(34))))
    return top
