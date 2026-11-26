"""inarybay_test.atz: the crate's test schemas (inarybay_cases.py) built and validated at compile time, each
described by `schema_text`; tests/model/inarybay_test.att compares the logged descriptions."""

from . import inarybay_mirror, inarybay, inarybay_cases, themodel


def module(builder):
    top = [
        builder.let("themodel", builder.import_local("themodel", themodel.FILE)),
        builder.let("inarybay", builder.import_local("inarybay", inarybay.FILE)),
    ]
    for name, build in inarybay_cases.CASES.items():
        mirror = inarybay_mirror.Mirror(builder, name)
        top += mirror.run(build)
        top.append(
            builder.call(builder.field(builder.use("inarybay"), "validate_schema"), builder.use(name + "_schema"))
        )
        top.append(
            builder.call(
                builder.module_builder.log(),
                builder.concatenate(
                    builder.string(name + ":\n"),
                    builder.call(builder.field(builder.use("inarybay"), "schema_text"), builder.use(name + "_schema")),
                ),
            )
        )
    return top
