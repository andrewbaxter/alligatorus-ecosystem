"""Migration-part builders shared by the good-ormning dialects (statement text, graph node descriptions)."""

from .common import tid, tok, ts
from .schema_common import gid


def comma_ids(L, t, list_, name, id_of):
    """`a, b, c` identifiers (`id_of(x)` of each element) into the tokens `t`."""
    e = L.e
    return e.seq(
        L.cell(name + "_first", L.true()),
        L.each(
            list_,
            name,
            L.if_(L.not_(L.cv(name + "_first")), ts(L, t, ",")),
            L.cset(name + "_first", L.false()),
            tid(L, t, id_of(e.v(name))),
        ),
    )


def stmt(L, push_stmt, *pieces):
    """A statement from pieces (pushed by `push_stmt(tokens)`): strings are `s`, ("id", expr) identifiers, ("s",
    expr) computed text."""
    e = L.e
    out = [e.let("t", tok(L))]
    for x in pieces:
        if isinstance(x, tuple):
            out.append(L.m(e.v("t"), x[0], x[1]))
        else:
            out.append(ts(L, e.v("t"), x))
    out.append(push_stmt(e.v("t")))
    return e.seq(*out)


def describe(L, n):
    """The node `n`'s description in messages."""
    e = L.e
    return L.match(
        n,
        "dn",
        [
            ("table", L.cat("table ", L.g(L.g(e.v("dn"), "def"), "id"))),
            ("field", L.cat("field ", e.fld(e.v("dn"), "table_id"), ".", L.g(e.fld(e.v("dn"), "def"), "id"))),
            (
                "constraint",
                L.cat("constraint ", e.fld(e.v("dn"), "table_id"), ".", L.g(e.fld(e.v("dn"), "def"), "id")),
            ),
            ("index", L.cat("index ", e.fld(e.v("dn"), "table_id"), ".", L.g(e.fld(e.v("dn"), "def"), "id"))),
        ],
    )


def child_renamed(L, n, kind_digit):
    """The pre-rename graph id of the child node `n` (of the kind `kind_digit`), if it or its table was renamed."""
    e = L.e
    d = e.fld(n, "def")
    return L.cond(
        L.or_(L.is_some(e.fld(n, "table_renamed_from")), L.is_some(L.g(d, "renamed_from"))),
        L.some(
            "str",
            gid(
                L,
                kind_digit,
                L.opt_or(e.fld(n, "table_renamed_from"), "trf", e.fld(n, "table_id")),
                L.opt_or(L.g(d, "renamed_from"), "drf", L.g(d, "id")),
            ),
        ),
        L.none("str"),
    )
