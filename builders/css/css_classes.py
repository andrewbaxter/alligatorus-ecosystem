"""css-classes.atz: unique class names over css.atz's stylesheets.

    classes((sheet, prefix))  a class maker writing into `sheet` (css.atz's `sheet(())`), its names `<prefix>-<n>`
                              (`prefix` an identifier no generated name can collide with: the maker's own)
    class_((maker, declarations))    a new class: the rule `.<name> { declarations }` added to the sheet, located at the
    call
                              (the declarations checked as css.atz's `rule` checks them); yields the name

A name is the maker's prefix and the class's number among the maker's classes, so two makers over one sheet need
different prefixes; nothing else names a class. The rule is an ordinary rule of the sheet: the name selects it in
further rules (`css.rule((sheet, "." + name + ":hover", declarations))`).
"""

from ..source_builder import entry
from ..target_builder import (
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


def _fail(builder, loc_, message):
    return builder.match_eresult(
        builder.eresult_error(string_type(builder), loc_, message),
        "__errors",
        builder.module_builder.panic(builder.string("css-classes: an error result held no error")),
        builder.module_builder.throw_(builder.use("__errors")),
    )


def _upper(builder):
    statements = []
    statements.append(builder.let("css", builder.import_local("css", "css.atz")))
    statements.append(builder.let("definer", builder.define()))
    statements.append(builder.option_type_let())

    def css_field(name):
        return builder.field(builder.use("css"), name)

    define_object(
        builder,
        statements,
        "maker",
        "css class maker",
        builder.record(
            entry("sheet", css_field("node_type")),
            entry("prefix", string_type(builder)),
            entry("count", int_type(builder)),
        ),
    )
    accessor(builder, statements, "maker", "sheet", css_field("node_type"))
    # the next class's name, counted
    method(
        builder,
        statements,
        "maker",
        "next",
        builder.tuple(),
        string_type(builder),
        builder.sequence(
            builder.let(
                "name",
                builder.concatenate(
                    inner_field(builder, "prefix"),
                    builder.string("-"),
                    builder.to_string(inner_field(builder, "count")),
                ),
            ),
            builder.increment(inner_field(builder, "count")),
            builder.return_(builder.use("name")),
        ),
    )
    for name in ["classes_loc", "class_loc"]:
        statements.append(
            builder.let(name + "_builder", builder.define_function(builder.use("definer"), "css_classes." + name))
        )
        statements.append(builder.let(name, builder.field(builder.use(name + "_builder"), "func")))
    # classes_loc({sheet, prefix, loc}): the prefix is checked as an identifier (a class selector's name)
    statements.append(
        builder.function_implementation(
            builder.use("classes_loc_builder"),
            builder.record(
                entry("sheet", css_field("node_type")),
                entry("prefix", string_type(builder)),
                entry("loc", builder.types_loc()),
            ),
            builder.option_type_some(object_type(builder, "maker")),
            builder.module_builder.option_some_type(errors_type(builder)),
            builder.stage(
                builder.sequence(
                    builder.if_only(
                        builder.not_(
                            builder.call(builder.lower(css_field("identifier_ok")), argument(builder, "prefix"))
                        ),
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
                            entry("count", builder.int_of(0)),
                        )
                    ),
                )
            ),
        )
    )
    # class_loc({maker, declarations, loc})
    statements.append(
        builder.function_implementation(
            builder.use("class_loc_builder"),
            builder.record(
                entry("maker", object_type(builder, "maker")),
                entry("declarations", builder.list_type(css_field("declaration_type"))),
                entry("loc", builder.types_loc()),
            ),
            builder.option_type_some(string_type(builder)),
            builder.module_builder.option_some_type(errors_type(builder)),
            builder.stage(
                builder.sequence(
                    builder.let("name", builder.call_method(argument(builder, "maker"), "next", builder.tuple())),
                    builder.let(
                        "__rule",
                        builder.call(
                            builder.lower(css_field("rule_loc")),
                            builder.record(
                                entry(
                                    "parent", builder.call_method(argument(builder, "maker"), "sheet", builder.tuple())
                                ),
                                entry("selector", builder.concatenate(builder.string("."), builder.use("name"))),
                                entry("declarations", argument(builder, "declarations")),
                                entry("loc", argument(builder, "loc")),
                            ),
                        ),
                    ),
                    builder.return_(builder.use("name")),
                )
            ),
        )
    )
    for name, implementation, fields in [
        ("classes", "classes_loc", ["sheet", "prefix"]),
        ("class_", "class_loc", ["maker", "declarations"]),
    ]:
        const_function(
            builder,
            statements,
            name + "_const_function",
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
                                builder.let("__arguments", graft(builder, argument(builder, "argument"))),
                                builder.return_(
                                    builder.call(
                                        builder.lower(lower_use(builder, implementation)),
                                        builder.record(
                                            *[
                                                entry(
                                                    field,
                                                    builder.module_builder.field(
                                                        builder.use("__arguments"), builder.number(i)
                                                    ),
                                                )
                                                for i, field in enumerate(fields)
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
    statements.append(builder.finish(builder.use("definer")))
    statements.append(
        builder.return_(
            builder.record(
                entry("classes", builder.field(builder.use("classes_const_function"), "func")),
                entry("class_", builder.field(builder.use("class__const_function"), "func")),
                entry("classes_loc", builder.use("classes_loc")),
                entry("class_loc", builder.use("class_loc")),
                entry("maker_type", object_type(builder, "maker")),
            )
        )
    )
    return statements


def module(builder):
    top = []
    top.append(builder.let("definitions", builder.lower(builder.module_builder.sequence(_upper(builder)))))
    top.append(
        builder.return_(
            builder.record(
                *[
                    entry(field, builder.field(builder.use("definitions"), field))
                    for field in ["classes", "class_", "classes_loc", "class_loc", "maker_type"]
                ]
            )
        )
    )
    return top
