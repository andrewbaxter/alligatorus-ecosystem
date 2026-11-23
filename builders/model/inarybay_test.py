"""inarybay-test.atz: the crate's test schemas (inarybay_cases.py) built and validated at compile time, each
described by `schema_text`; tests/model/inarybay-test.att compares the logged descriptions."""

from . import iby_mirror, inarybay, inarybay_cases, themodel


def module(builder):
    top = [
        builder.let("tm", builder.import_local("tm", themodel.FILE)),
        builder.let("ib", builder.import_local("ib", inarybay.FILE)),
    ]
    for name, build in inarybay_cases.CASES.items():
        mirror = iby_mirror.Mirror(builder, name)
        top += mirror.run(build)
        top.append(builder.call(builder.field(builder.use("ib"), "validate_schema"), builder.use(name + "_s")))
        top.append(
            builder.call(
                builder.module_builder.log(),
                builder.concatenate(
                    builder.string(name + ":\n"),
                    builder.call(builder.field(builder.use("ib"), "schema_text"), builder.use(name + "_s")),
                ),
            )
        )
    return top
