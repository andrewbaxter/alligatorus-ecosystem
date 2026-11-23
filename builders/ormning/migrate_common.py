"""Migration-part builders shared by the good-ormning dialects (statement text, graph node descriptions)."""

from .common import tokens_push_identifier, new_tokens, tokens_push
from .schema_common import graph_id


def comma_identifiers(library, t, list_, name, id_of):
    """`a, b, c` identifiers (`id_of(x)` of each element) into the tokens `t`."""
    builder = library.builder
    return builder.sequence(
        library.cell(name + "_first", library.true()),
        library.each(
            list_,
            name,
            library.if_(library.not_(library.cv(name + "_first")), tokens_push(library, t, ",")),
            library.cset(name + "_first", library.false()),
            tokens_push_identifier(library, t, id_of(builder.use(name))),
        ),
    )


def statement(library, push_stmt, *pieces):
    """A statement from pieces (pushed by `push_stmt(tokens)`): strings are `s`, ("id", expr) identifiers, ("s",
    expr) computed text."""
    builder = library.builder
    out = [builder.let("t", new_tokens(library))]
    for x in pieces:
        if isinstance(x, tuple):
            out.append(library.m(builder.use("t"), x[0], x[1]))
        else:
            out.append(tokens_push(library, builder.use("t"), x))
    out.append(push_stmt(builder.use("t")))
    return builder.sequence(*out)


def describe(library, n):
    """The node `n`'s description in messages."""
    builder = library.builder
    return library.match(
        n,
        "dn",
        [
            ("table", library.cat("table ", library.g(library.g(builder.use("dn"), "def"), "id"))),
            (
                "field",
                library.cat(
                    "field ",
                    builder.field(builder.use("dn"), "table_id"),
                    ".",
                    library.g(builder.field(builder.use("dn"), "def"), "id"),
                ),
            ),
            (
                "constraint",
                library.cat(
                    "constraint ",
                    builder.field(builder.use("dn"), "table_id"),
                    ".",
                    library.g(builder.field(builder.use("dn"), "def"), "id"),
                ),
            ),
            (
                "index",
                library.cat(
                    "index ",
                    builder.field(builder.use("dn"), "table_id"),
                    ".",
                    library.g(builder.field(builder.use("dn"), "def"), "id"),
                ),
            ),
        ],
    )


def child_renamed(library, n, kind_digit):
    """The pre-rename graph id of the child node `n` (of the kind `kind_digit`), if it or its table was renamed."""
    builder = library.builder
    d = builder.field(n, "def")
    return library.cond(
        library.or_(
            library.is_some(builder.field(n, "table_renamed_from")), library.is_some(library.g(d, "renamed_from"))
        ),
        library.some(
            "str",
            graph_id(
                library,
                kind_digit,
                library.option_or(builder.field(n, "table_renamed_from"), "trf", builder.field(n, "table_id")),
                library.option_or(library.g(d, "renamed_from"), "drf", library.g(d, "id")),
            ),
        ),
        library.none("str"),
    )
