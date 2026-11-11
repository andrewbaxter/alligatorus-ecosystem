"""css-classes.atz: unique class names over css.atz's stylesheets.

    classes((sheet, prefix))  a class maker writing into `sheet` (css.atz's `sheet(())`), its names `<prefix>-<n>`
                              (`prefix` an identifier no generated name can collide with: the maker's own)
    class_((maker, decls))    a new class: the rule `.<name> { decls }` added to the sheet, located at the call
                              (the declarations checked as css.atz's `rule` checks them); yields the name

A name is the maker's prefix and the class's number among the maker's classes, so two makers over one sheet need
different prefixes; nothing else names a class. The rule is an ordinary rule of the sheet: the name selects it in
further rules (`css.rule((sheet, "." + name + ":hover", decls))`).
"""

from ..eco_mb import p
from ..target_mb import (
    a,
    accessor,
    body,
    errs_t,
    const_eval_in,
    const_fn,
    def_obj,
    graft,
    in_,
    int_t,
    loc,
    lv,
    method,
    mk,
    str_,
    t,
    xx,
)

FILE = "css-classes.atz"


def _fail(e, loc_, msg):
    return e.match_of(
        e.eresult_err(str_(e), loc_, msg),
        "__x",
        None,
        p("ok", e.mb.panic(e.s("css-classes: an error result held no error"))),
        p("errs", e.mb.throw_(e.v("__x"))),
    )


def _upper(e):
    x = []
    x.append(e.let("css", e.import_local("css", "css.atz")))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    css_t = lambda name: e.fld(e.v("css"), name)
    def_obj(
        e,
        x,
        "maker",
        "css class maker",
        e.rec(p("sheet", css_t("node_t")), p("prefix", str_(e)), p("n", int_t(e))),
    )
    accessor(e, x, "maker", "sheet", css_t("node_t"))
    # the next class's name, counted
    method(
        e,
        x,
        "maker",
        "next",
        e.tup(),
        str_(e),
        e.seq(
            e.let("name", e.cat(in_(e, "prefix"), e.s("-"), e.to_str(in_(e, "n")))),
            e.incr(in_(e, "n")),
            e.ret(e.v("name")),
        ),
    )
    for name in ["classes_loc", "class_loc"]:
        x.append(e.let(name + "_b", e.def_func(e.v("d"), "css_classes." + name)))
        x.append(e.let(name, e.fld(e.v(name + "_b"), "func")))
    # classes_loc({sheet, prefix, loc}): the prefix is checked as an identifier (a class selector's name)
    x.append(
        e.func_impl(
            e.v("classes_loc_b"),
            e.rec(p("sheet", css_t("node_t")), p("prefix", str_(e)), p("loc", e.types_loc())),
            e.option_type_some(t(e, "maker")),
            e.mb.opt_some_type(errs_t(e)),
            e.stage(
                e.seq(
                    e.if_only(
                        e.not_(e.call(e.lower(css_t("ident_ok")), a(e, "prefix"))),
                        _fail(
                            e,
                            a(e, "loc"),
                            e.cat(e.s("css-classes: a class prefix must be a CSS identifier: "), a(e, "prefix")),
                        ),
                    ),
                    e.ret(mk(e, "maker", p("sheet", a(e, "sheet")), p("prefix", a(e, "prefix")), p("n", e.int_of(0)))),
                )
            ),
        )
    )
    # class_loc({maker, decls, loc})
    x.append(
        e.func_impl(
            e.v("class_loc_b"),
            e.rec(p("maker", t(e, "maker")), p("decls", e.list_type(css_t("decl_t"))), p("loc", e.types_loc())),
            e.option_type_some(str_(e)),
            e.mb.opt_some_type(errs_t(e)),
            e.stage(
                e.seq(
                    e.let("name", e.call_m(a(e, "maker"), "next", e.tup())),
                    e.let(
                        "__r",
                        e.call(
                            e.lower(css_t("rule_loc")),
                            e.rec(
                                p("parent", e.call_m(a(e, "maker"), "sheet", e.tup())),
                                p("selector", e.cat(e.s("."), e.v("name"))),
                                p("decls", a(e, "decls")),
                                p("loc", a(e, "loc")),
                            ),
                        ),
                    ),
                    e.ret(e.v("name")),
                )
            ),
        )
    )
    for name, impl, fields in [
        ("classes", "classes_loc", ["sheet", "prefix"]),
        ("class_", "class_loc", ["maker", "decls"]),
    ]:
        const_fn(
            e,
            x,
            name + "_cb",
            name,
            body(
                e,
                e.ret(
                    const_eval_in(
                        e,
                        xx(e),
                        loc(e),
                        e.stage(
                            e.seq(
                                e.let("__a", graft(e, a(e, "argument"))),
                                e.ret(
                                    e.call(
                                        e.lower(lv(e, impl)),
                                        e.rec(
                                            *[p(f, e.mb.field(e.v("__a"), e.n(i))) for i, f in enumerate(fields)],
                                            p("loc", e.lower(loc(e))),
                                        ),
                                    )
                                ),
                            )
                        ),
                    )
                ),
            ),
        )
    x.append(e.finish(e.v("d")))
    x.append(
        e.ret(
            e.rec(
                p("classes", e.fld(e.v("classes_cb"), "func")),
                p("class_", e.fld(e.v("class__cb"), "func")),
                p("classes_loc", e.v("classes_loc")),
                p("class_loc", e.v("class_loc")),
                p("maker_t", t(e, "maker")),
            )
        )
    )
    return x


def module(e):
    top = []
    top.append(e.let("k", e.lower(e.mb.seq(_upper(e)))))
    top.append(
        e.ret(e.rec(*[p(f, e.fld(e.v("k"), f)) for f in ["classes", "class_", "classes_loc", "class_loc", "maker_t"]]))
    )
    return top
