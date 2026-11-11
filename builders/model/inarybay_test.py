"""inarybay-test.atz: the crate's test schemas (inarybay_cases.py) built and validated at compile time, each
described by `schema_text`; tests/model/inarybay-test.att compares the logged descriptions."""

from . import iby_mirror, inarybay, inarybay_cases, themodel


def module(e):
    top = [e.let("tm", e.import_local("tm", themodel.FILE)), e.let("ib", e.import_local("ib", inarybay.FILE))]
    for name, build in inarybay_cases.CASES.items():
        m = iby_mirror.Mirror(e, name)
        top += m.run(build)
        top.append(e.call(e.fld(e.v("ib"), "validate_schema"), e.v(name + "_s")))
        top.append(
            e.call(e.mb.log(), e.cat(e.s(name + ":\n"), e.call(e.fld(e.v("ib"), "schema_text"), e.v(name + "_s"))))
        )
    return top
