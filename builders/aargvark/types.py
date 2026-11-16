"""aargvark.atz's description of the data types a syntax yields (aargvark.py's module docstring is the contract): what
each target layer lays out as its own types. Host objects in the module's definition set `d`:

- a value type (`vt`): an object whose `view(())` is one of `bool`, `int` (`{signed, bits}`), `float` (`{bits}`),
  `string`, `list` (`{elem}`), `map` (`{key, value}`), `option` (`{elem}`) or `named` (`{decl}`), made by the
  functions `vt_<tag>`;
- a declared type (`decl`): `id`, `name`, `doc`, `kind` (`struct`, `union` or `enum`) and `members` in declaration
  order (a struct's fields, a union's variants, an enum's choices), made by `decl_new({name, doc, kind})` and
  filled with `d.member({name, doc, payload})`;
- a member: `id`, `name`, `doc`, `payload` (an option of a value type: a field's type, a variant's payload, none for
  a variant without one and every enum choice) and `type(())` (the payload of a field, which always has one).

`vt_text(vt)` and `decls_text(decls)` describe them, one line per declared type and one indented line per member,
for logs."""

from ..eco_mb import p
from ..target_mb import set_func, t
from .syntax import _getters, _in, _record, _union, arg, method, opt_t, panic, rec_of, rec_t, str_t, union_of

VT_TAGS = ["bool", "string", "int", "float", "list", "map", "option", "named"]
DECL_KINDS = ["struct", "union", "enum"]


def declarations(e, top):
    """The records and unions of the description (the objects `vt`, `decl` and `member` are declared with the
    syntax's objects; `int_r` and `float_r` are the syntax's)."""
    vt = t(e, "vt")
    _record(e, top, "vlist", "aargvark vt list", [("elem", vt)])
    _record(e, top, "vmap", "aargvark vt map", [("key", vt), ("value", vt)])
    _record(e, top, "vnamed", "aargvark vt named", [("decl", t(e, "decl"))])
    _union(
        e,
        top,
        "vt",
        [
            ("bool", None),
            ("string", None),
            ("int", rec_t(e, "int")),
            ("float", rec_t(e, "float")),
            ("list", rec_t(e, "vlist")),
            ("map", rec_t(e, "vmap")),
            ("option", rec_t(e, "vlist")),
            ("named", rec_t(e, "vnamed")),
        ],
    )
    _union(e, top, "dkind", [(k, None) for k in DECL_KINDS])


DECL_FIELDS = lambda e: [
    ("id", e.mb.types_unique()),
    ("name", str_t(e)),
    ("doc", str_t(e)),
    ("kind", e.v("dkind_t")),
    ("members", e.list_type(t(e, "member"))),
]
MEMBER_FIELDS = lambda e: [
    ("id", e.mb.types_unique()),
    ("name", str_t(e)),
    ("doc", str_t(e)),
    ("payload", opt_t(e, t(e, "vt"))),
]


def impls(e, top):
    top.append(e.object_impl(e.v("vt"), e.rec(p("view", e.v("vt_t")))))
    method(e, top, "vt", "view", e.tup(), e.v("vt_t"), e.seq(e.ret(_in(e, "view"))))
    for obj, fields in [("decl", DECL_FIELDS(e)), ("member", MEMBER_FIELDS(e))]:
        top.append(e.object_impl(e.v(obj), e.rec(*[p(n, ty_) for n, ty_ in fields])))
        _getters(e, top, obj, fields)
    method(
        e,
        top,
        "member",
        "type",
        e.tup(),
        t(e, "vt"),
        e.seq(
            e.ret(
                e.match_of(
                    _in(e, "payload"),
                    "__pl",
                    None,
                    p("some", e.v("__pl")),
                    p("none", panic(e, e.s("the member "), _in(e, "name"), e.s(" has no payload"))),
                )
            )
        ),
    )
    method(
        e,
        top,
        "decl",
        "member",
        e.rec(p("name", str_t(e)), p("doc", str_t(e)), p("payload", opt_t(e, t(e, "vt")))),
        t(e, "member"),
        e.seq(
            e.foreach(
                _in(e, "members"),
                "__m",
                e.if_only(
                    e.eq(e.call_m0(e.v("__m"), "name"), arg(e, "name")),
                    panic(e, e.s("the type "), _in(e, "name"), e.s(" already has a member named "), arg(e, "name")),
                ),
            ),
            e.let(
                "__mb",
                e.call(
                    e.lower(e.fld(e.v("member"), "new")),
                    e.rec(
                        p("id", e.call(e.eval_builtin("fresh_unique"), e.tup())),
                        p("name", arg(e, "name")),
                        p("doc", arg(e, "doc")),
                        p("payload", arg(e, "payload")),
                    ),
                ),
            ),
            e.push(_in(e, "members"), e.v("__mb")),
            e.ret(e.v("__mb")),
        ),
    )


def vt_new(e, view):
    return e.call(e.lower(e.fld(e.v("vt"), "new")), e.rec(p("view", view)))


def funcs(e, top):
    """The value type constructors `vt_<tag>`, `decl_new`, and the texts."""
    vt = t(e, "vt")
    for tag in ["bool", "string"]:
        set_func(e, top, "aargvark", "vt_" + tag, e.tup(), vt, e.seq(e.ret(vt_new(e, union_of(e, "vt", tag)))))
    set_func(
        e,
        top,
        "aargvark",
        "vt_int",
        e.rec(p("signed", e.mb.types_bool()), p("bits", e.mb.types_int())),
        vt,
        e.seq(
            e.ret(
                vt_new(
                    e,
                    union_of(
                        e, "vt", "int", rec_of(e, "int", p("signed", arg(e, "signed")), p("bits", arg(e, "bits")))
                    ),
                )
            )
        ),
    )
    set_func(
        e,
        top,
        "aargvark",
        "vt_float",
        e.rec(p("bits", e.mb.types_int())),
        vt,
        e.seq(e.ret(vt_new(e, union_of(e, "vt", "float", rec_of(e, "float", p("bits", arg(e, "bits"))))))),
    )
    for tag in ["list", "option"]:
        set_func(
            e,
            top,
            "aargvark",
            "vt_" + tag,
            vt,
            vt,
            e.seq(e.ret(vt_new(e, union_of(e, "vt", tag, rec_of(e, "vlist", p("elem", e.v("arg"))))))),
        )
    set_func(
        e,
        top,
        "aargvark",
        "vt_map",
        e.tup(vt, vt),
        vt,
        e.seq(
            e.ret(
                vt_new(
                    e,
                    union_of(
                        e,
                        "vt",
                        "map",
                        rec_of(
                            e,
                            "vmap",
                            p("key", e.mb.field(e.v("arg"), e.n(0))),
                            p("value", e.mb.field(e.v("arg"), e.n(1))),
                        ),
                    ),
                )
            )
        ),
    )
    set_func(
        e,
        top,
        "aargvark",
        "vt_named",
        t(e, "decl"),
        vt,
        e.seq(e.ret(vt_new(e, union_of(e, "vt", "named", rec_of(e, "vnamed", p("decl", e.v("arg"))))))),
    )
    kind = arg(e, "kind")
    set_func(
        e,
        top,
        "aargvark",
        "decl_new",
        e.rec(p("name", str_t(e)), p("doc", str_t(e)), p("kind", str_t(e))),
        t(e, "decl"),
        e.seq(
            e.let(
                "__k",
                e.if_else(
                    e.eq(kind, e.s("struct")),
                    union_of(e, "dkind", "struct"),
                    e.if_else(
                        e.eq(kind, e.s("union")),
                        union_of(e, "dkind", "union"),
                        e.if_else(
                            e.eq(kind, e.s("enum")),
                            union_of(e, "dkind", "enum"),
                            panic(e, e.s("a declared type is a struct, union or enum, not "), kind),
                        ),
                    ),
                ),
            ),
            e.ret(
                e.call(
                    e.lower(e.fld(e.v("decl"), "new")),
                    e.rec(
                        p("id", e.call(e.eval_builtin("fresh_unique"), e.tup())),
                        p("name", arg(e, "name")),
                        p("doc", arg(e, "doc")),
                        p("kind", e.v("__k")),
                        p("members", e.list_new(e.lower(t(e, "member")))),
                    ),
                )
            ),
        ),
    )
    vtt = lambda x: e.call(e.lower(e.fld(e.v("vt_text_b"), "func")), x)
    bits = lambda prefix: e.cat(e.s(prefix), e.to_str(e.fld(e.v("__r"), "bits")))
    set_func(
        e,
        top,
        "aargvark",
        "vt_text",
        vt,
        str_t(e),
        e.seq(
            e.ret(
                e.match_of(
                    e.call_m0(e.v("arg"), "view"),
                    "__r",
                    None,
                    p("bool", e.cat(e.s("bool"))),
                    p("string", e.cat(e.s("string"))),
                    p("int", e.if_else(e.fld(e.v("__r"), "signed"), bits("int"), bits("uint"))),
                    p("float", bits("float")),
                    p("list", e.cat(e.s("list("), vtt(e.fld(e.v("__r"), "elem")), e.s(")"))),
                    p("option", e.cat(e.s("option("), vtt(e.fld(e.v("__r"), "elem")), e.s(")"))),
                    p(
                        "map",
                        e.cat(
                            e.s("map("),
                            vtt(e.fld(e.v("__r"), "key")),
                            e.s(", "),
                            vtt(e.fld(e.v("__r"), "value")),
                            e.s(")"),
                        ),
                    ),
                    p("named", e.cat(e.call_m0(e.fld(e.v("__r"), "decl"), "name"))),
                )
            )
        ),
    )

    def desc(value):
        return e.if_else(
            e.eq(e.call_m0(value, "doc"), e.s("")), e.cat(e.s("")), e.cat(e.s(" -- "), e.call_m0(value, "doc"))
        )

    set_func(
        e,
        top,
        "aargvark",
        "decls_text",
        e.list_type(t(e, "decl")),
        str_t(e),
        e.seq(
            e.let("__lines", e.list_new(str_t(e))),
            e.foreach(
                e.v("arg"),
                "__d",
                e.seq(
                    e.let(
                        "__kind",
                        e.match_of(
                            e.call_m0(e.v("__d"), "kind"),
                            "__k",
                            None,
                            *[p(k, e.cat(e.s(k))) for k in DECL_KINDS],
                        ),
                    ),
                    e.push(
                        e.v("__lines"), e.cat(e.call_m0(e.v("__d"), "name"), e.s(": "), e.v("__kind"), desc(e.v("__d")))
                    ),
                    e.foreach(
                        e.call_m0(e.v("__d"), "members"),
                        "__m",
                        e.push(
                            e.v("__lines"),
                            e.cat(
                                e.s("  "),
                                e.call_m0(e.v("__m"), "name"),
                                e.match_of(
                                    e.call_m0(e.v("__m"), "payload"),
                                    "__pl",
                                    None,
                                    p("some", e.cat(e.s(": "), vtt(e.v("__pl")))),
                                    p("none", e.cat(e.s(""))),
                                ),
                                desc(e.v("__m")),
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(e.join(e.v("__lines"), "\n")),
        ),
    )
