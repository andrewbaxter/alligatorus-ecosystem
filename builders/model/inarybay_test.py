"""inarybay-test.atz: the crate's test schemas (inarybay_fixture.py) built at compile time and described;
tests/model/inarybay-test.att compares the log."""

from . import inarybay, inarybay_fixture, themodel


def module(e):
    top = [e.let("tm", e.import_local("tm", themodel.FILE)), e.let("ib", e.import_local("ib", inarybay.FILE))]
    names = inarybay_fixture.cases(e, top)
    for name in names:
        top.append(
            e.call(
                e.mb.log(), e.cat(e.s("== " + name + "\n"), e.call(e.fld(e.v("ib"), "schema_text"), e.v("s_" + name)))
            )
        )
    return top
