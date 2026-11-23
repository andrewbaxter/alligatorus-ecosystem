"""themodel-test.atz: the shapes model (fixture.py) built and described at compile time;
tests/model/themodel-test.att compares the logged description."""

from . import fixture, themodel


def module(builder):
    top = []
    top.append(builder.let("themodel", builder.import_local("themodel", themodel.FILE)))
    fixture.shapes(builder, top, "themodel")
    top.append(
        builder.call(
            builder.module_builder.log(),
            builder.call(builder.field(builder.use("themodel"), "model_text"), builder.use("m")),
        )
    )
    top.append(
        builder.call(
            builder.module_builder.log(),
            builder.call_method_no_argument(
                builder.call_method(builder.use("m"), "handle", builder.string("Point")), "description"
            ),
        )
    )
    # the field handle a generator would be given: its type read back
    top.append(
        builder.call(
            builder.module_builder.log(),
            builder.call(
                builder.field(builder.use("themodel"), "ref_text"),
                builder.call_method_no_argument(builder.use("extra"), "type"),
            ),
        )
    )
    return top
