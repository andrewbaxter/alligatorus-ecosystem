"""Migration-part builders shared by the good-ormning dialects (statement text, graph node descriptions)."""

from .common import tid, tok, ts
from .schema_common import gid


def comma_ids(L, t, list_, name, id_of):
    """`a, b, c` identifiers (`id_of(x)` of each element) into the tokens `t`."""
    builder = L.builder
    return builder.sequence(
        L.cell(name + "_first", L.true()),
        L.each(
            list_,
            name,
            L.if_(L.not_(L.cv(name + "_first")), ts(L, t, ",")),
            L.cset(name + "_first", L.false()),
            tid(L, t, id_of(builder.use(name))),
        ),
    )


def stmt(L, push_stmt, *pieces):
    """A statement from pieces (pushed by `push_stmt(tokens)`): strings are `s`, ("id", expr) identifiers, ("s",
    expr) computed text."""
    builder = L.builder
    out = [builder.let("t", tok(L))]
    for x in pieces:
        if isinstance(x, tuple):
            out.append(L.m(builder.use("t"), x[0], x[1]))
        else:
            out.append(ts(L, builder.use("t"), x))
    out.append(push_stmt(builder.use("t")))
    return builder.sequence(*out)


def describe(L, n):
    """The node `n`'s description in messages."""
    builder = L.builder
    return L.match(
        n,
        "dn",
        [
            ("table", L.cat("table ", L.g(L.g(builder.use("dn"), "def"), "id"))),
            (
                "field",
                L.cat(
                    "field ",
                    builder.field(builder.use("dn"), "table_id"),
                    ".",
                    L.g(builder.field(builder.use("dn"), "def"), "id"),
                ),
            ),
            (
                "constraint",
                L.cat(
                    "constraint ",
                    builder.field(builder.use("dn"), "table_id"),
                    ".",
                    L.g(builder.field(builder.use("dn"), "def"), "id"),
                ),
            ),
            (
                "index",
                L.cat(
                    "index ",
                    builder.field(builder.use("dn"), "table_id"),
                    ".",
                    L.g(builder.field(builder.use("dn"), "def"), "id"),
                ),
            ),
        ],
    )


def child_renamed(L, n, kind_digit):
    """The pre-rename graph id of the child node `n` (of the kind `kind_digit`), if it or its table was renamed."""
    builder = L.builder
    d = builder.field(n, "def")
    return L.cond(
        L.or_(L.is_some(builder.field(n, "table_renamed_from")), L.is_some(L.g(d, "renamed_from"))),
        L.some(
            "str",
            gid(
                L,
                kind_digit,
                L.opt_or(builder.field(n, "table_renamed_from"), "trf", builder.field(n, "table_id")),
                L.opt_or(L.g(d, "renamed_from"), "drf", L.g(d, "id")),
            ),
        ),
        L.none("str"),
    )
