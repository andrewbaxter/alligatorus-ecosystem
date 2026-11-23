"""css-classes.atz: unique class names over css.atz's stylesheets.

    classes((sheet, prefix))  a class maker writing into `sheet` (css.atz's `sheet(())`), its names `<prefix>-<n>`
                              (`prefix` an identifier no generated name can collide with: the maker's own)
    class_((maker, decls))    a new class: the rule `.<name> { decls }` added to the sheet, located at the call
                              (the declarations checked as css.atz's `rule` checks them); yields the name

A name is the maker's prefix and the class's number among the maker's classes, so two makers over one sheet need
different prefixes; nothing else names a class. The rule is an ordinary rule of the sheet: the name selects it in
further rules (`css.rule((sheet, "." + name + ":hover", decls))`).
"""

from ..eco_mb import entry
from ..target_mb import (
    argument,
    accessor,
    body,
    errors_type,
    const_eval_in,
    const_function,
    define_object,
    graft,
    inner_field,
    int_type,
    loc,
    lower_use,
    method,
    construct,
    string_type,
    object_type,
    xx,
)

FILE = "css-classes.atz"


def _fail(builder, loc_, msg):
    return builder.match_eresult(
        builder.eresult_error(string_type(builder), loc_, msg),
        "__x",
        builder.module_builder.panic(builder.string("css-classes: an error result held no error")),
        builder.module_builder.throw_(builder.use("__x")),
    )


def _upper(builder):
    x = []
    x.append(builder.let("css", builder.import_local("css", "css.atz")))
    x.append(builder.let("d", builder.define()))
    x.append(builder.option_type_let())

    def css_t(name):
        return builder.field(builder.use("css"), name)

    define_object(
        builder,
        x,
        "maker",
        "css class maker",
        builder.record(
            entry("sheet", css_t("node_t")), entry("prefix", string_type(builder)), entry("n", int_type(builder))
        ),
    )
    accessor(builder, x, "maker", "sheet", css_t("node_t"))
    # the next class's name, counted
    method(
        builder,
        x,
        "maker",
        "next",
        builder.tuple(),
        string_type(builder),
        builder.sequence(
            builder.let(
                "name",
                builder.concatenate(
                    inner_field(builder, "prefix"), builder.string("-"), builder.to_string(inner_field(builder, "n"))
                ),
            ),
            builder.increment(inner_field(builder, "n")),
            builder.return_(builder.use("name")),
        ),
    )
    for name in ["classes_loc", "class_loc"]:
        x.append(builder.let(name + "_b", builder.define_function(builder.use("d"), "css_classes." + name)))
        x.append(builder.let(name, builder.field(builder.use(name + "_b"), "func")))
    # classes_loc({sheet, prefix, loc}): the prefix is checked as an identifier (a class selector's name)
    x.append(
        builder.function_implementation(
            builder.use("classes_loc_b"),
            builder.record(
                entry("sheet", css_t("node_t")),
                entry("prefix", string_type(builder)),
                entry("loc", builder.types_loc()),
            ),
            builder.option_type_some(object_type(builder, "maker")),
            builder.module_builder.option_some_type(errors_type(builder)),
            builder.stage(
                builder.sequence(
                    builder.if_only(
                        builder.not_(builder.call(builder.lower(css_t("ident_ok")), argument(builder, "prefix"))),
                        _fail(
                            builder,
                            argument(builder, "loc"),
                            builder.concatenate(
                                builder.string("css-classes: a class prefix must be a CSS identifier: "),
                                argument(builder, "prefix"),
                            ),
                        ),
                    ),
                    builder.return_(
                        construct(
                            builder,
                            "maker",
                            entry("sheet", argument(builder, "sheet")),
                            entry("prefix", argument(builder, "prefix")),
                            entry("n", builder.int_of(0)),
                        )
                    ),
                )
            ),
        )
    )
    # class_loc({maker, decls, loc})
    x.append(
        builder.function_implementation(
            builder.use("class_loc_b"),
            builder.record(
                entry("maker", object_type(builder, "maker")),
                entry("decls", builder.list_type(css_t("decl_t"))),
                entry("loc", builder.types_loc()),
            ),
            builder.option_type_some(string_type(builder)),
            builder.module_builder.option_some_type(errors_type(builder)),
            builder.stage(
                builder.sequence(
                    builder.let("name", builder.call_method(argument(builder, "maker"), "next", builder.tuple())),
                    builder.let(
                        "__r",
                        builder.call(
                            builder.lower(css_t("rule_loc")),
                            builder.record(
                                entry(
                                    "parent", builder.call_method(argument(builder, "maker"), "sheet", builder.tuple())
                                ),
                                entry("selector", builder.concatenate(builder.string("."), builder.use("name"))),
                                entry("decls", argument(builder, "decls")),
                                entry("loc", argument(builder, "loc")),
                            ),
                        ),
                    ),
                    builder.return_(builder.use("name")),
                )
            ),
        )
    )
    for name, impl, fields in [
        ("classes", "classes_loc", ["sheet", "prefix"]),
        ("class_", "class_loc", ["maker", "decls"]),
    ]:
        const_function(
            builder,
            x,
            name + "_cb",
            name,
            body(
                builder,
                builder.return_(
                    const_eval_in(
                        builder,
                        xx(builder),
                        loc(builder),
                        builder.stage(
                            builder.sequence(
                                builder.let("__a", graft(builder, argument(builder, "argument"))),
                                builder.return_(
                                    builder.call(
                                        builder.lower(lower_use(builder, impl)),
                                        builder.record(
                                            *[
                                                entry(
                                                    f,
                                                    builder.module_builder.field(builder.use("__a"), builder.number(i)),
                                                )
                                                for i, f in enumerate(fields)
                                            ],
                                            entry("loc", builder.lower(loc(builder))),
                                        ),
                                    )
                                ),
                            )
                        ),
                    )
                ),
            ),
        )
    x.append(builder.finish(builder.use("d")))
    x.append(
        builder.return_(
            builder.record(
                entry("classes", builder.field(builder.use("classes_cb"), "func")),
                entry("class_", builder.field(builder.use("class__cb"), "func")),
                entry("classes_loc", builder.use("classes_loc")),
                entry("class_loc", builder.use("class_loc")),
                entry("maker_t", object_type(builder, "maker")),
            )
        )
    )
    return x


def module(builder):
    top = []
    top.append(builder.let("k", builder.lower(builder.module_builder.sequence(_upper(builder)))))
    top.append(
        builder.return_(
            builder.record(
                *[
                    entry(f, builder.field(builder.use("k"), f))
                    for f in ["classes", "class_", "classes_loc", "class_loc", "maker_t"]
                ]
            )
        )
    )
    return top
