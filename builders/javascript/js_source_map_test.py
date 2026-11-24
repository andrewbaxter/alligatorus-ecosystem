"""js_source_map_test.atz: a js app dir whose statements come through a const function's expansion, so its frame sidecar
must chain each expanded statement to the call that produced it (tests/javascript/js_source_map_test.att checks the
map).
"""

from .. import target_builder

from ..target_builder import body, const_eval_in, const_function, loc, xx


def _bytes_type(builder):
    return builder.call(builder.module_builder.types_array(), builder.module_builder.types_byte())


def _utf8(builder, text):
    return builder.call(builder.module_builder.eval_str_utf8(), text)


def module(builder):
    top = []
    top.append(builder.let("js", builder.import_local("js", "js_es2020.atz")))
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())
    # `twice(())` expands to two calls of the caller's `callee`: both statements' frames have the call as their parent.
    const_function(
        builder,
        top,
        "twice_definition",
        "twice",
        body(
            builder,
            builder.return_(
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.stage(
                        builder.sequence(
                            builder.call(builder.use("callee"), builder.string("a")),
                            builder.call(builder.use("callee"), builder.string("b")),
                        )
                    ),
                )
            ),
        ),
    )
    top.append(builder.finish(builder.use("definer")))
    top.append(builder.let("twice", builder.field(builder.use("twice_definition"), "func")))
    top.append(builder.let("js_module", builder.call(builder.field(builder.use("js"), "new"), builder.tuple())))
    # the global `callee` is a declaration (a host value), lowered into the body that calls it
    top.append(
        builder.let(
            "callee",
            builder.call(
                builder.field(builder.use("js"), "global_function"),
                builder.record(
                    builder.entry("name", builder.string("callee")),
                    builder.entry(
                        "type",
                        builder.call(
                            builder.field(builder.use("js"), "function"),
                            builder.record(
                                builder.entry("parameters", builder.tuple(builder.field(builder.use("js"), "string"))),
                                builder.entry("return_type", builder.field(builder.use("js"), "void")),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(
        target_builder.module_must(
            builder,
            builder.call_method(
                builder.use("js_module"),
                "run",
                builder.stage(
                    builder.sequence(
                        # the declaration lowered: the place `twice`'s expansion calls as `callee`
                        builder.let("callee", builder.lower(builder.use("callee"))),
                        builder.call(builder.use("callee"), builder.string("direct")),
                        builder.call(builder.lower(builder.use("twice")), builder.tuple()),
                    )
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "out",
            target_builder.module_must(
                builder,
                builder.call_method(
                    builder.use("js_module"),
                    "render",
                    builder.record(builder.entry("frames", builder.string("frames.json"))),
                ),
            ),
        )
    )
    top.append(
        builder.return_(
            builder.call(
                builder.module_builder.builtin("dir"),
                builder.map_new(
                    builder.module_builder.types_string(),
                    _bytes_type(builder),
                    builder.entry(
                        "main.js",
                        _utf8(
                            builder,
                            builder.concatenate(
                                builder.field(builder.use("out"), "js"),
                                builder.string("//# sourceMappingURL=main.js.map\n"),
                            ),
                        ),
                    ),
                    builder.entry("main.js.map", _utf8(builder, builder.field(builder.use("out"), "map"))),
                    builder.entry("frames.json", _utf8(builder, builder.field(builder.use("out"), "frames"))),
                ),
            )
        )
    )
    return top
