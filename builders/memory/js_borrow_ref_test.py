"""js_borrow_ref_test.atz: lifetimes.atz borrows on the js target (the value model of
docs/borrows-per-target-2026-11-20.md: a reference to an object place is the object, to a slot value the value), built
to a directory and run under node (tests/memory/js_borrow_ref_test.sh checks the lines and the source map):
- `field 5`: an owned local object's (`destructor.local`) field assigned in a function taking a mutable borrow of it;
- `size 1`: an owned local `Map` grown by a mutating method (`set`) called in a function taking a mutable borrow of it;
- `shared 3`: an owned local number read in a function taking a shared borrow of it;
- `level 6`: an object owned through a lifetime set (`lifetimes.own`), a field assigned, read through `point_level_0`.
The `-gen` variant (tests/memory/js_borrow_ref_test_gen.att) adds functions `js.generated_function` generates
(`generator` of js_borrow_ref_test_gen_library.atz, this builder's `generator_library`, a generator over the parameter
code values): `gen 9` a field assigned through the generated function's mutable borrow parameter, `genpass 4` that
parameter passed on to `set_x`; `-err-gen` is a build failure: the generated body keeps a mutable borrow of a number
field (bound), which the value model refuses as `-err-part` does for a staged body. The `-err` variants are build
failures (tests/memory/js-borrow-ref-test-err-*.att): a mutable borrow of a slot value (a number, an object's number
field) cannot be kept (bound, passed, returned) on this target, and a mutable borrow of an object passed to a function
cannot replace the object in the caller: a plain object through the target's `write` of a kept reference, an owned
handle through the borrow layer's replacement in place (the old value taken out of the place and the new one put in:
refused where the kept reference no longer reaches the place, the aspect's `is_place`).
"""

from .. import target_builder
from ..core import values
from ..source_builder import entry
from ..javascript.js_reference_test import _bytes_type, _js_define, _function_type, _js_field, _utf8
from ..javascript.js_test_builder import log_number as _log

TEST = "test"
ERROR_BIND = "error_bind"
ERROR_PASS = "error_pass"
ERROR_RETURN = "error_return"
ERROR_PART = "error_part"
ERROR_SET = "error_set"
ERROR_SWAP = "error_swap"
GENERATED = "generated"
ERROR_GENERATED = "error_generated"
GENERATOR_LIBRARY = "generator_library"
GENERATOR_LIBRARY_FILE = "js_borrow_ref_test_gen_library.atz"


def module(builder, kind):
    if kind == GENERATOR_LIBRARY:
        return generator_library(builder)
    top = [
        builder.let("js", builder.import_local("js", "js_es2020.atz")),
        builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes.atz")),
        builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")),
        builder.let("js_module", builder.call(_js_field(builder, "new"), builder.tuple())),
        builder.let("number", _js_field(builder, "number")),
        builder.let("point", _js_define(builder, "object", builder.entry("name", builder.string("Point")))),
        _js_define(
            builder,
            "members",
            entry("object", builder.use("point")),
            entry("fields", builder.record(entry("x", builder.use("number")))),
            entry("methods", builder.record()),
        ),
        builder.let("map_type", _js_define(builder, "object", builder.entry("name", builder.string("Map")))),
        _js_define(
            builder,
            "members",
            entry("object", builder.use("map_type")),
            entry("fields", builder.record(entry("size", builder.use("number")))),
            entry(
                "methods",
                builder.record(
                    entry(
                        "set",
                        _function_type(
                            builder, [_js_field(builder, "string"), builder.use("number")], builder.use("map_type")
                        ),
                    )
                ),
            ),
        ),
    ]
    string, void = _js_field(builder, "string"), _js_field(builder, "void")
    for name, js_name, type_ in [
        ("log", "console.log", _function_type(builder, [string], void)),
        ("to_string", "String", _function_type(builder, [builder.use("number")], string)),
        (
            "map_new",
            "Map",
            _js_define(
                builder,
                "constructor",
                entry("parameters", builder.tuple()),
                entry("return_type", builder.use("map_type")),
            ),
        ),
    ]:
        top.append(
            builder.let(
                name,
                _js_define(builder, "global_function", entry("name", builder.string(js_name)), entry("type", type_)),
            )
        )
    # the owned locals the checks lend by reference (a plain value never converts to a borrow)
    for name, under in [
        ("number_owned_local", "number"),
        ("point_owned_local", "point"),
        ("map_owned_local", "map_type"),
    ]:
        top.append(
            builder.let(
                name,
                builder.field(
                    builder.call(builder.field(builder.use("destructor"), "local"), builder.use(under)), "own"
                ),
            )
        )
    for name, of in [
        ("point_mutable", ("mut_type", "point")),
        ("map_mutable", ("mut_type", "map_type")),
        ("number_mutable", ("mut_type", "number")),
        ("number_reference", ("ref_type", "number")),
    ]:
        top.append(builder.let(name, builder.call(builder.field(builder.use("lifetimes"), of[0]), builder.use(of[1]))))
    # the owned handle of the swap check: an object adopted by a destructor type whose destroy does nothing
    top.append(
        builder.let(
            "block",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    entry("under", builder.use("point")), entry("destroy", builder.stage(builder.sequence()))
                ),
            ),
        )
    )
    for name, field in [("block_owned", "own"), ("block_mutable", "mut")]:
        top.append(builder.let(name, builder.field(builder.use("block"), field)))
    top.append(
        builder.let(
            "lifetime_set",
            builder.call(
                builder.field(builder.use("lifetimes"), "set"),
                builder.record(entry("name", builder.string("b")), entry("count", builder.number(1))),
            ),
        )
    )
    top.append(
        builder.let(
            "point_owner",
            builder.call(
                builder.field(builder.use("lifetimes"), "own"),
                builder.record(entry("set", builder.use("lifetime_set")), entry("under", builder.use("point"))),
            ),
        )
    )
    top.append(
        builder.let(
            "point_level_0",
            builder.call(
                builder.field(builder.use("lifetimes"), "at"),
                builder.record(
                    entry("set", builder.use("lifetime_set")),
                    entry("index", builder.number(0)),
                    entry("under", builder.use("point")),
                ),
            ),
        )
    )

    def function(name, parameters, result_type, body):
        """A js function `name` over the parameters `parameters` (name, type variable) returning the type variable
        `result_type` (None: void), its body staged over the parameter names."""
        top.append(
            builder.let(
                name,
                _js_define(
                    builder,
                    "internal_function",
                    entry("module", builder.use("js_module")),
                    entry("name", builder.string(name)),
                    entry(
                        "parameters",
                        builder.tuple(*[builder.string(parameter_name) for parameter_name, _ in parameters]),
                    ),
                    entry(
                        "type",
                        _function_type(
                            builder,
                            [builder.use(parameter_type) for _, parameter_type in parameters],
                            builder.use(result_type) if result_type is not None else void,
                        ),
                    ),
                    entry("body", builder.stage(builder.sequence(body))),
                ),
            )
        )

    function(
        "set_x",
        [("borrow", "point_mutable"), ("replacement", "number")],
        None,
        builder.module_builder.set(builder.field(builder.use("borrow"), "x"), builder.use("replacement")),
    )
    function(
        "put",
        [("borrow", "map_mutable")],
        None,
        builder.call_method(builder.use("borrow"), "set", builder.tuple(builder.string("k"), builder.number(1))),
    )
    function("get_value", [("reference", "number_reference")], "number", builder.return_(builder.use("reference")))
    if kind == ERROR_PASS:
        # a mutable borrow of a number passed: the callee's variable would be a copy
        function(
            "set_value",
            [("borrow", "number_mutable"), ("replacement", "number")],
            None,
            builder.module_builder.set(builder.use("borrow"), builder.use("replacement")),
        )
    if kind == ERROR_RETURN:
        # a mutable borrow of a number returned: the result would be a copy
        function("keep", [("borrow", "number_mutable")], "number_mutable", builder.return_(builder.use("borrow")))
    if kind == ERROR_SET:
        # the object replaced through a mutable borrow of it: the caller's variable would keep the old object
        function(
            "set_point",
            [("borrow", "point_mutable"), ("replacement", "point")],
            None,
            builder.module_builder.set(builder.use("borrow"), builder.use("replacement")),
        )
    if kind == ERROR_SWAP:
        # the handle replaced through a mutable borrow of it: the caller's variable would keep the old handle
        function(
            "swap",
            [("slot", "block_mutable")],
            None,
            builder.sequence(
                builder.let(
                    "new_block",
                    builder.module_builder.as_(
                        builder.module_builder.as_(
                            builder.record(entry("x", builder.number(42))), builder.lower(builder.use("point"))
                        ),
                        builder.lower(builder.use("block_owned")),
                    ),
                ),
                builder.module_builder.set(
                    builder.use("slot"), builder.call(builder.field(builder.use("new_block"), "move"), builder.tuple())
                ),
            ),
        )

    def lower_use(name):
        return builder.lower(builder.use(name))

    if kind in (GENERATED, ERROR_GENERATED):
        top.append(builder.let("generator_library", builder.import_local("generator_library", GENERATOR_LIBRARY_FILE)))

        def generated_function(name, form):
            """A js function `name` over (`borrow`: point_mutable, `replacement`: number) generated by the library's
            `generator{form}`."""
            top.append(
                builder.let(
                    name,
                    _js_define(
                        builder,
                        "generated_function",
                        entry("module", builder.use("js_module")),
                        entry("name", builder.string(name)),
                        entry("parameters", builder.tuple(builder.string("borrow"), builder.string("replacement"))),
                        entry(
                            "type", _function_type(builder, [builder.use("point_mutable"), builder.use("number")], void)
                        ),
                        entry("loc", builder.call(builder.eval_builtin("expr_loc"), builder.stage(builder.sequence()))),
                        entry(
                            "gen",
                            builder.call(
                                builder.field(builder.use("generator_library"), "make_generator"),
                                builder.record(
                                    entry("form", builder.string(form)),
                                    entry("callee", builder.use("set_x")),
                                    entry("kept", builder.use("number_mutable")),
                                ),
                            ),
                        ),
                    ),
                )
            )

        if kind == GENERATED:
            generated_function("generated_set", "set")
            generated_function("generated_pass", "pass")
        if kind == ERROR_GENERATED:
            generated_function("generated_keep", "keep")

    def point(value, owned):
        return builder.module_builder.as_(
            builder.module_builder.as_(builder.record(entry("x", builder.number(value))), lower_use("point")),
            lower_use(owned),
        )

    statements = [
        builder.let("owned_point", point(1, "point_owned_local")),
        builder.call(lower_use("set_x"), builder.tuple(builder.use("owned_point"), builder.number(5))),
        _log(builder, "field", builder.field(builder.use("owned_point"), "x")),
        builder.let(
            "owned_map",
            builder.module_builder.as_(
                builder.call(lower_use("map_new"), builder.tuple()), lower_use("map_owned_local")
            ),
        ),
        builder.call(lower_use("put"), builder.use("owned_map")),
        _log(builder, "size", builder.field(builder.use("owned_map"), "size")),
        builder.let("owned_number", builder.module_builder.as_(builder.number(3), lower_use("number_owned_local"))),
        _log(builder, "shared", builder.call(lower_use("get_value"), builder.use("owned_number"))),
    ]
    if kind == ERROR_BIND:
        statements += [
            builder.let(
                "number_borrow", builder.module_builder.as_(builder.use("owned_number"), lower_use("number_mutable"))
            ),
            builder.module_builder.set(builder.use("number_borrow"), builder.number(2)),
        ]
    if kind == ERROR_PASS:
        statements.append(
            builder.call(lower_use("set_value"), builder.tuple(builder.use("owned_number"), builder.number(7)))
        )
    if kind == ERROR_RETURN:
        statements.append(builder.call(lower_use("keep"), builder.use("owned_number")))
    if kind == ERROR_PART:
        statements += [
            builder.let(
                "field_borrow",
                builder.module_builder.as_(builder.field(builder.use("owned_point"), "x"), lower_use("number_mutable")),
            ),
            builder.module_builder.set(builder.use("field_borrow"), builder.number(2)),
        ]
    if kind == ERROR_SET:
        statements.append(
            builder.call(
                lower_use("set_point"),
                builder.tuple(
                    builder.use("owned_point"),
                    builder.module_builder.as_(builder.record(entry("x", builder.number(8))), lower_use("point")),
                ),
            )
        )
    if kind == ERROR_SWAP:
        statements += [
            builder.let("owned", point(1, "block_owned")),
            builder.call(lower_use("swap"), builder.use("owned")),
        ]
    if kind == GENERATED:
        statements += [
            builder.call(lower_use("generated_set"), builder.tuple(builder.use("owned_point"), builder.number(9))),
            _log(builder, "gen", builder.field(builder.use("owned_point"), "x")),
            builder.call(lower_use("generated_pass"), builder.tuple(builder.use("owned_point"), builder.number(4))),
            _log(builder, "genpass", builder.field(builder.use("owned_point"), "x")),
        ]
    if kind == ERROR_GENERATED:
        statements.append(
            builder.call(lower_use("generated_keep"), builder.tuple(builder.use("owned_point"), builder.number(2)))
        )
    statements += [
        builder.let("level_owned", point(1, "point_owner")),
        builder.module_builder.set(builder.field(builder.use("level_owned"), "x"), builder.number(6)),
        builder.let(
            "level_reference", builder.module_builder.as_(builder.use("level_owned"), lower_use("point_level_0"))
        ),
        _log(builder, "level", builder.field(builder.use("level_reference"), "x")),
    ]
    top.append(
        target_builder.module_must(
            builder, builder.call_method(builder.use("js_module"), "run", builder.stage(builder.sequence(*statements)))
        )
    )
    top.append(
        builder.let(
            "out",
            target_builder.module_must(
                builder,
                builder.call_method(
                    builder.use("js_module"), "render", builder.record(entry("frames", builder.string("frames.json")))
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
                    entry(
                        "main.js",
                        _utf8(
                            builder,
                            builder.concatenate(
                                builder.field(builder.use("out"), "js"),
                                builder.string("//# sourceMappingURL=main.js.map\n"),
                            ),
                        ),
                    ),
                    entry("main.js.map", _utf8(builder, builder.field(builder.use("out"), "map"))),
                    entry("frames.json", _utf8(builder, builder.field(builder.use("out"), "frames"))),
                ),
            )
        )
    )
    return top


def generator_library(builder):
    """js_borrow_ref_test_gen_library.atz: the generator the `-gen` variants hand `js.generated_function` (an object is
    made in staged code, so a library's const function makes it). `make_generator({form, callee, kept})` yields
    `generator{form, callee, kept}`, a callable over the parameter code values of a function over `borrow` (a mutable
    borrow of a point) and `replacement` (a number): its body the staged piece `form` names, `set` (`borrow.x =
    replacement`), `pass` (`callee((borrow, replacement))`) or `keep` (a mutable borrow of `borrow.x`, of type `kept`,
    bound in the body and assigned `replacement`). Generators are equal by `form`."""
    out = [
        builder.let("values", builder.import_local("values", values.FILE)),
        builder.let("definer", builder.define()),
        builder.option_type_let(),
    ]
    target_builder.define_empty_binding(builder, out, "generator_binding", "js_borrow_ref_test generator binding")

    def take(index):
        return target_builder.unwrap_or(
            builder,
            builder.call_method(
                builder.use("elements"), "get", target_builder.index_key(builder, builder.int_of(index))
            ),
            target_builder.fail_return(builder),
        )

    def piece(staged):
        return target_builder.ok_code_value(builder, target_builder.staged_in(builder, staged))

    def form_is(name):
        return builder.equal(target_builder.inner_field(builder, "form"), builder.string(name))

    borrow_parameter, value_parameter = target_builder.graft(
        builder, builder.use("borrow_parameter")
    ), target_builder.graft(builder, builder.use("value_parameter"))
    fields = [
        ("form", target_builder.string_type(builder)),
        ("callee", builder.module_builder.eval_value()),
        ("kept", target_builder.eval_type(builder)),
    ]
    target_builder.callable_type(
        builder,
        out,
        "generator",
        builder.concatenate(
            builder.string("js_borrow_ref_test generator "), target_builder.inner_field(builder, "form")
        ),
        fields,
        lambda other: builder.equal(
            target_builder.inner_field(builder, "form"),
            target_builder.aspect_call(builder, target_builder.xx(builder), other, "generator_interface", "form"),
        ),
        "generator_binding",
        [
            builder.let(
                "elements",
                target_builder.composite_parts(builder, target_builder.argument(builder, "argument"), "record"),
            ),
            builder.let("borrow_parameter", take(0)),
            builder.let("value_parameter", take(1)),
            builder.return_(
                builder.if_else(
                    form_is("set"),
                    piece(builder.module_builder.set(builder.field(borrow_parameter, "x"), value_parameter)),
                    builder.if_else(
                        form_is("pass"),
                        piece(
                            builder.call(
                                builder.lower(target_builder.inner_field(builder, "callee")),
                                builder.tuple(borrow_parameter, value_parameter),
                            )
                        ),
                        piece(
                            builder.sequence(
                                builder.let(
                                    "kept_borrow",
                                    builder.module_builder.as_(
                                        builder.field(borrow_parameter, "x"),
                                        builder.lower(target_builder.inner_field(builder, "kept")),
                                    ),
                                ),
                                builder.module_builder.set(builder.use("kept_borrow"), value_parameter),
                            )
                        ),
                    ),
                )
            ),
        ],
    )
    out.append(
        builder.let("make_generator_definition", builder.define_function(builder.use("definer"), "make_generator"))
    )
    out.append(
        builder.function_implementation(
            builder.use("make_generator_definition"),
            builder.record(*[entry(field, field_type) for field, field_type in fields]),
            builder.option_type_some(builder.module_builder.eval_value()),
            builder.module_builder.option_none_type(),
            builder.stage(
                target_builder.body(
                    builder,
                    builder.return_(
                        builder.call(
                            builder.eval_builtin("value_empty"),
                            builder.module_builder.as_(
                                target_builder.construct(
                                    builder,
                                    "generator",
                                    *[entry(field, target_builder.argument(builder, field)) for field, _ in fields]
                                ),
                                target_builder.eval_type(builder),
                            ),
                        )
                    ),
                )
            ),
        )
    )
    out.append(builder.finish(builder.use("definer")))
    out.append(
        builder.return_(
            builder.record(entry("make_generator", builder.field(builder.use("make_generator_definition"), "func")))
        )
    )
    return out
