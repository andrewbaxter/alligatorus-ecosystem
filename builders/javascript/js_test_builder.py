"""Helpers shared by the js test apps (js-loop-test, js-reference-test)."""


def log_number(builder, label, number):
    """Logs `label number` (`number` a number) through the level's `log` (console.log) and `str` (String) imports."""
    return builder.call(
        builder.lower(builder.use("log")),
        builder.module_builder.operator_add(
            builder.module_builder.as_(
                builder.string(label + " "), builder.lower(builder.field(builder.use("js"), "string"))
            ),
            builder.call(builder.lower(builder.use("to_string")), number),
        ),
    )
