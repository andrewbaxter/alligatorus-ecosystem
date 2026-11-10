"""themodel-test.atz: the shapes model (fixture.py) built and described at compile time;
tests/model/themodel-test.att compares the logged description."""

from . import fixture, themodel


def module(e):
    top = []
    top.append(e.let("tm", e.import_local("tm", themodel.FILE)))
    fixture.shapes(e, top, "tm")
    top.append(e.call(e.mb.log(), e.call(e.fld(e.v("tm"), "model_text"), e.v("m"))))
    top.append(e.call(e.mb.log(), e.call_m0(e.call_m(e.v("m"), "handle", e.s("Point")), "description")))
    # the field handle a generator would be given: its type read back
    top.append(e.call(e.mb.log(), e.call(e.fld(e.v("tm"), "ref_text"), e.call_m0(e.v("extra"), "type"))))
    return top
