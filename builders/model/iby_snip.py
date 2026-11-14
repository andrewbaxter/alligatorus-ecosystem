"""Snippet helpers shared by the inarybay generators (inarybay-dynamic.atz, inarybay-llvm.atz): their constant
functions' host bodies make code as snippets (stages const-evaluated in the caller's context: `S`), reach module
bindings two stages up (`up`, `G`, `ib_call` one up) and host locals one up (`lo`), and pass graph values by their uid
keys (`lo_key`)."""

from ..eco_mb import p
from ..target_mb import (
    a,
    const_arg,
    cv_no,
    cve_code,
    graft,
    loc,
    ok_cve,
    ret_m,
    staged_in,
    tuple_elements,
    unwrap_m,
    xx,
)

from .gen import object_lets

SNIPPET = 2


def up(e, expr):
    for _ in range(SNIPPET):
        expr = e.lower(expr)
    return expr


def lo(e, name):
    return e.lower(e.v(name))


def key(e, expr):
    return e.mb.as_(expr, e.mb.types_constkey())


def lo_key(e, var):
    """A graph value (a host binding) lowered into a snippet as its uid key."""
    return e.lower(key(e, e.fld(e.v(var), "uid")))


def G(e, name, *args):
    """In a snippet: a call of the constant function `name` (its code spliced in)."""
    return e.call(up(e, e.fld(e.v(name + "_b"), "func")), e.tup(*args))


def ret_code(e, cv):
    return ret_m(e, ok_cve(e, cv))


def S(e, expr):
    return staged_in(e, expr)


def seq_codes(e, list_expr):
    return cv_no(
        e,
        unwrap_m(
            e,
            e.pipe(
                e.fld(xx(e), "target"),
                e.fld(e.mb.eval_target(), "seq"),
                e.rec(p("loc", loc(e)), p("entries", list_expr)),
            ),
            e.mb.types_cve(),
        ),
    )


def push_code(e, list_name, cv):
    return e.push(e.v(list_name), cve_code(e, cv))


def ib(e, *path):
    return e.fld(e.v("ib"), *path)


def ib_call(e, name, *args):
    """A call of an inarybay.atz function from a host body (lowered once)."""
    f = e.lower(ib(e, name))
    if len(args) == 1:
        return e.call(f, args[0])
    return e.call(f, e.tup(*args))


def args(e, label, specs):
    """Host statements binding the constant function's tuple argument: `specs` (name, spec) pairs; spec None takes
    the code value as it is, "scope"/"node"/"port"/"net" a graph value by its key (the codec bound first), else a
    `const_arg` spec."""
    out = tuple_elements(e, label + ": the argument has another shape", a(e, "argument"), "__t", len(specs))
    for i, (name, spec) in enumerate(specs):
        cv = e.call_m(e.v("__t"), "get", e.int_of(i))
        if spec is None:
            out.append(e.let(name, cv))
        elif spec in ("scope", "node", "port", "net"):
            out += const_arg(e, label, cv, "key", name + "_key", name)
            out.append(e.let(name, e.call_m(e.v("codec"), spec + "_by", e.v(name + "_key"))))
        else:
            out += const_arg(e, label, cv, spec, name, name)
    return out


def with_len(e, base_stmts, len_stmts):
    """Host: the code of `base_stmts`, plus `len_stmts` when the length port's assignment does anything (`lmode`
    bound; the crate drops the check with the assignment)."""
    return e.if_else(
        e.eq(e.v("lmode"), e.int_of(0)),
        ret_code(e, S(e, e.seq(*base_stmts))),
        ret_code(e, S(e, e.seq(*base_stmts, *len_stmts))),
    )


def object_read(e, graph, type_handle, field_value, assign, empty):
    """Host: an object node's reading code (`node` bound): its struct from its fields' values (`field_value()` the
    cve of the field port bound as `fp`; `empty()` the cve of a struct without fields, None for the cast of the
    empty record: gen.object_lets), `assign(value)` storing it as the output's value (the port bound as `p_out`)."""
    return e.seq(
        e.let("p_out", ib_call(e, "port_named", e.v("node"), e.s("output"))),
        *object_lets(e, graph, type_handle, field_value, empty),
        ret_code(e, S(e, e.seq(e.let("__o", graft(e, e.v("rec"))), assign(e.v("__o"))))),
    )
