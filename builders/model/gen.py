"""Pieces shared by the model generators (themodel-dynamic, model-json-dynamic, inarybay-dynamic)."""


def map_lookup(e, map_, key, missing):
    """Statements returning `map_`'s entry for `key` (as a constant key); `missing` (a panic) when it has none."""
    return e.seq(
        e.let("__k", e.mb.as_(key, e.mb.types_constkey())),
        e.if_only(e.not_(e.call_m(map_, "has", e.v("__k"))), missing),
        e.ret(e.call_m(map_, "get", e.v("__k"))),
    )


def gen_body(e, name, piece, *extra):
    """A generated function's body: a stage calling the constant function bound from `name_b` over the codec `c`,
    the model piece `piece` (lowered: a constant or a key) and the parameters `extra` (the code is made when the
    body compiles)."""
    return e.stage(e.call(e.lower(e.lower(e.fld(e.v(name + "_b"), "func"))), e.tup(e.lower(e.v("c")), piece, *extra)))
