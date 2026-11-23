"""js-borrow-ref-test.atz: lifetimes.atz borrows on the js target (the value model of
docs/borrows-per-target-2026-11-20.md: a reference to an object place is the object, to a slot value the value), built
to a directory and run under node (tests/memory/js-borrow-ref-test.sh checks the lines and the source map):
- `field 5`: an owned local object's (`destructor.local`) field assigned in a function taking a mutable borrow of it;
- `size 1`: an owned local `Map` grown by a mutating method (`set`) called in a function taking a mutable borrow of it;
- `shared 3`: an owned local number read in a function taking a shared borrow of it;
- `level 6`: an object owned through a lifetime set (`lifetimes.own`), a field assigned, read through `L0`.
The `-gen` variant (tests/memory/js-borrow-ref-test-gen.att) adds functions `js.gen_fn` generates (`jgen` of
js-borrow-ref-test-gen-lib.atz, this builder's `generator_library`, a generator over the parameter code values): `gen 9`
a field assigned through the generated function's mutable borrow parameter, `genpass 4` that parameter passed on to
`setx`;
`-err-gen` is a build failure: the generated body keeps a mutable borrow of a number field (bound), which the value
model refuses as `-err-part` does for a staged body.
The `-err` variants are build failures (tests/memory/js-borrow-ref-test-err-*.att): a mutable borrow of a slot value (a
number, an object's number field) cannot be kept (bound, passed, returned) on this target, and a mutable borrow of an
object passed to a function cannot replace the object in the caller: a plain object through the target's `write` of a
kept reference, an owned handle through the borrow layer's replacement in place (the old value taken out of the place
and the new one put in: refused where the kept reference no longer reaches the place, the aspect's `is_place`).
"""

from .. import target_mb
from ..core import values
from ..eco_mb import entry
from ..javascript.js_reference_test import _bytes_t, _def, _fn, _jsf, _utf8
from ..javascript.js_test_mb import log_num as _log

TEST = "test"
ERR_BIND = "err_bind"
ERR_PASS = "err_pass"
ERR_RETURN = "err_ret"
ERR_PART = "err_part"
ERR_SET = "err_set"
ERR_SWAP = "err_swap"
GENERATED = "gen"
ERR_GENERATED = "err_gen"
GENERATOR_LIBRARY = "gen_lib"
GENERATOR_LIBRARY_FILE = "js-borrow-ref-test-gen-lib.atz"


def module(builder, kind):
    if kind == GENERATOR_LIBRARY:
        return generator_library(builder)
    top = [
        builder.let("js", builder.import_local("js", "js-es2020.atz")),
        builder.let("lt", builder.import_local("lifetimes", "lifetimes.atz")),
        builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")),
        builder.let("m", builder.call(_jsf(builder, "new"), builder.tuple())),
        builder.let("number", _jsf(builder, "number")),
        builder.let("point", _def(builder, "object", builder.entry("name", builder.string("Point")))),
        _def(
            builder,
            "members",
            entry("object", builder.use("point")),
            entry("fields", builder.record(entry("x", builder.use("number")))),
            entry("methods", builder.record()),
        ),
        builder.let("map_t", _def(builder, "object", builder.entry("name", builder.string("Map")))),
        _def(
            builder,
            "members",
            entry("object", builder.use("map_t")),
            entry("fields", builder.record(entry("size", builder.use("number")))),
            entry(
                "methods",
                builder.record(
                    entry("set", _fn(builder, [_jsf(builder, "string"), builder.use("number")], builder.use("map_t")))
                ),
            ),
        ),
    ]
    string, void = _jsf(builder, "string"), _jsf(builder, "void")
    for name, js_name, type_ in [
        ("log", "console.log", _fn(builder, [string], void)),
        ("str", "String", _fn(builder, [builder.use("number")], string)),
        ("map_new", "Map", _def(builder, "ctor", entry("params", builder.tuple()), entry("ret", builder.use("map_t")))),
    ]:
        top.append(
            builder.let(name, _def(builder, "global_fn", entry("name", builder.string(js_name)), entry("ty", type_)))
        )
    # the owned locals the checks lend by reference (a plain value never converts to a borrow)
    for name in ["number", "point", "map_t"]:
        top.append(
            builder.let(
                name + "_own",
                builder.field(
                    builder.call(builder.field(builder.use("destructor"), "local"), builder.use(name)), "own"
                ),
            )
        )
    for name, of in [
        ("point_mut", ("mut_type", "point")),
        ("map_mut", ("mut_type", "map_t")),
        ("number_mut", ("mut_type", "number")),
        ("number_ref", ("ref_type", "number")),
    ]:
        top.append(builder.let(name, builder.call(builder.field(builder.use("lt"), of[0]), builder.use(of[1]))))
    # the owned handle of the swap check: an object adopted by a destructor type whose destroy does nothing
    top.append(
        builder.let(
            "blk",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    entry("under", builder.use("point")), entry("destroy", builder.stage(builder.sequence()))
                ),
            ),
        )
    )
    for field in ["own", "mut"]:
        top.append(builder.let("blk_" + field, builder.field(builder.use("blk"), field)))
    top.append(
        builder.let(
            "lset",
            builder.call(
                builder.field(builder.use("lt"), "set"),
                builder.record(entry("name", builder.string("b")), entry("count", builder.number(1))),
            ),
        )
    )
    top.append(
        builder.let(
            "lown",
            builder.call(
                builder.field(builder.use("lt"), "own"),
                builder.record(entry("set", builder.use("lset")), entry("under", builder.use("point"))),
            ),
        )
    )
    top.append(
        builder.let(
            "l0",
            builder.call(
                builder.field(builder.use("lt"), "at"),
                builder.record(
                    entry("set", builder.use("lset")),
                    entry("index", builder.number(0)),
                    entry("under", builder.use("point")),
                ),
            ),
        )
    )

    def function(name, parameters, result_type, body):
        """A js function `name` over the parameters `params` (name, type variable) returning the type variable `ret`
        (None: void), its body staged over the parameter names."""
        top.append(
            builder.let(
                name,
                _def(
                    builder,
                    "func_fn",
                    entry("mod", builder.use("m")),
                    entry("name", builder.string(name)),
                    entry(
                        "params", builder.tuple(*[builder.string(parameter_name) for parameter_name, _ in parameters])
                    ),
                    entry(
                        "ty",
                        _fn(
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
        "setx",
        [("m", "point_mut"), ("v", "number")],
        None,
        builder.module_builder.set(builder.field(builder.use("m"), "x"), builder.use("v")),
    )
    function(
        "put",
        [("m", "map_mut")],
        None,
        builder.call_method(builder.use("m"), "set", builder.tuple(builder.string("k"), builder.number(1))),
    )
    function("getn", [("r", "number_ref")], "number", builder.return_(builder.use("r")))
    if kind == ERR_PASS:
        # a mutable borrow of a number passed: the callee's variable would be a copy
        function(
            "setn",
            [("m", "number_mut"), ("v", "number")],
            None,
            builder.module_builder.set(builder.use("m"), builder.use("v")),
        )
    if kind == ERR_RETURN:
        # a mutable borrow of a number returned: the result would be a copy
        function("keep", [("m", "number_mut")], "number_mut", builder.return_(builder.use("m")))
    if kind == ERR_SET:
        # the object replaced through a mutable borrow of it: the caller's variable would keep the old object
        function(
            "setp",
            [("m", "point_mut"), ("v", "point")],
            None,
            builder.module_builder.set(builder.use("m"), builder.use("v")),
        )
    if kind == ERR_SWAP:
        # the handle replaced through a mutable borrow of it: the caller's variable would keep the old handle
        function(
            "swap",
            [("b", "blk_mut")],
            None,
            builder.sequence(
                builder.let(
                    "nb",
                    builder.module_builder.as_(
                        builder.module_builder.as_(
                            builder.record(entry("x", builder.number(42))), builder.lower(builder.use("point"))
                        ),
                        builder.lower(builder.use("blk_own")),
                    ),
                ),
                builder.module_builder.set(
                    builder.use("b"), builder.call(builder.field(builder.use("nb"), "move"), builder.tuple())
                ),
            ),
        )

    def lower_use(name):
        return builder.lower(builder.use(name))

    if kind in (GENERATED, ERR_GENERATED):
        top.append(builder.let("jgl", builder.import_local("jgl", GENERATOR_LIBRARY_FILE)))

        def generated_function(name, form):
            """A js function `name` over (`m`: point_mut, `v`: number) generated by the library's `jgen{form}`."""
            top.append(
                builder.let(
                    name,
                    _def(
                        builder,
                        "gen_fn",
                        entry("mod", builder.use("m")),
                        entry("name", builder.string(name)),
                        entry("params", builder.tuple(builder.string("m"), builder.string("v"))),
                        entry("ty", _fn(builder, [builder.use("point_mut"), builder.use("number")], void)),
                        entry("loc", builder.call(builder.eval_builtin("expr_loc"), builder.stage(builder.sequence()))),
                        entry(
                            "gen",
                            builder.call(
                                builder.field(builder.use("jgl"), "gen"),
                                builder.record(
                                    entry("form", builder.string(form)),
                                    entry("callee", builder.use("setx")),
                                    entry("kept", builder.use("number_mut")),
                                ),
                            ),
                        ),
                    ),
                )
            )

        if kind == GENERATED:
            generated_function("gset", "set")
            generated_function("gpass", "pass")
        if kind == ERR_GENERATED:
            generated_function("gkeep", "keep")

    def point(value, owned):
        return builder.module_builder.as_(
            builder.module_builder.as_(builder.record(entry("x", builder.number(value))), lower_use("point")),
            lower_use(owned),
        )

    statements = [
        builder.let("pt", point(1, "point_own")),
        builder.call(lower_use("setx"), builder.tuple(builder.use("pt"), builder.number(5))),
        _log(builder, "field", builder.field(builder.use("pt"), "x")),
        builder.let(
            "mp",
            builder.module_builder.as_(builder.call(lower_use("map_new"), builder.tuple()), lower_use("map_t_own")),
        ),
        builder.call(lower_use("put"), builder.use("mp")),
        _log(builder, "size", builder.field(builder.use("mp"), "size")),
        builder.let("n", builder.module_builder.as_(builder.number(3), lower_use("number_own"))),
        _log(builder, "shared", builder.call(lower_use("getn"), builder.use("n"))),
    ]
    if kind == ERR_BIND:
        statements += [
            builder.let("nm", builder.module_builder.as_(builder.use("n"), lower_use("number_mut"))),
            builder.module_builder.set(builder.use("nm"), builder.number(2)),
        ]
    if kind == ERR_PASS:
        statements.append(builder.call(lower_use("setn"), builder.tuple(builder.use("n"), builder.number(7))))
    if kind == ERR_RETURN:
        statements.append(builder.call(lower_use("keep"), builder.use("n")))
    if kind == ERR_PART:
        statements += [
            builder.let(
                "pm", builder.module_builder.as_(builder.field(builder.use("pt"), "x"), lower_use("number_mut"))
            ),
            builder.module_builder.set(builder.use("pm"), builder.number(2)),
        ]
    if kind == ERR_SET:
        statements.append(
            builder.call(
                lower_use("setp"),
                builder.tuple(
                    builder.use("pt"),
                    builder.module_builder.as_(builder.record(entry("x", builder.number(8))), lower_use("point")),
                ),
            )
        )
    if kind == ERR_SWAP:
        statements += [builder.let("b", point(1, "blk_own")), builder.call(lower_use("swap"), builder.use("b"))]
    if kind == GENERATED:
        statements += [
            builder.call(lower_use("gset"), builder.tuple(builder.use("pt"), builder.number(9))),
            _log(builder, "gen", builder.field(builder.use("pt"), "x")),
            builder.call(lower_use("gpass"), builder.tuple(builder.use("pt"), builder.number(4))),
            _log(builder, "genpass", builder.field(builder.use("pt"), "x")),
        ]
    if kind == ERR_GENERATED:
        statements.append(builder.call(lower_use("gkeep"), builder.tuple(builder.use("pt"), builder.number(2))))
    statements += [
        builder.let("o", point(1, "lown")),
        builder.module_builder.set(builder.field(builder.use("o"), "x"), builder.number(6)),
        builder.let("ol", builder.module_builder.as_(builder.use("o"), lower_use("l0"))),
        _log(builder, "level", builder.field(builder.use("ol"), "x")),
    ]
    top.append(
        target_mb.module_must(
            builder, builder.call_method(builder.use("m"), "run", builder.stage(builder.sequence(*statements)))
        )
    )
    top.append(
        builder.let(
            "out",
            target_mb.module_must(
                builder,
                builder.call_method(
                    builder.use("m"), "render", builder.record(entry("frames", builder.string("frames.json")))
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
                    _bytes_t(builder),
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
    """js-borrow-ref-test-gen-lib.atz: the generator the `-gen` variants hand `js.gen_fn` (an object is made in staged
    code, so a library's const function makes it). `gen({form, callee, kept})` yields `jgen{form, callee, kept}`, a
    callable over the parameter code values of a function over `m` (a mutable borrow of a point) and `v` (a number):
    its body the staged piece `form` names, `set` (`m.x = v`), `pass` (`callee((m, v))`) or `keep` (a mutable borrow
    of `m.x`, of type `kept`, bound in the body and assigned `v`). Generators are equal by `form`."""
    out = [
        builder.let("values", builder.import_local("values", values.FILE)),
        builder.let("d", builder.define()),
        builder.option_type_let(),
    ]
    target_mb.define_empty_binding(builder, out, "jgebinding", "js-borrow-ref-test generator binding")

    def take(index):
        return target_mb.unwrap_or(
            builder,
            builder.call_method(builder.use("els"), "get", target_mb.index_key(builder, builder.int_of(index))),
            target_mb.fail_return(builder),
        )

    def piece(staged):
        return target_mb.ok_code_value(builder, target_mb.staged_in(builder, staged))

    def form_is(name):
        return builder.equal(target_mb.inner_field(builder, "form"), builder.string(name))

    borrow_parameter, value_parameter = target_mb.graft(builder, builder.use("pm")), target_mb.graft(
        builder, builder.use("pv")
    )
    fields = [
        ("form", target_mb.string_type(builder)),
        ("callee", builder.module_builder.eval_value()),
        ("kept", target_mb.eval_type(builder)),
    ]
    target_mb.callable_type(
        builder,
        out,
        "jgen",
        builder.concatenate(builder.string("js-borrow-ref-test generator "), target_mb.inner_field(builder, "form")),
        fields,
        lambda other: builder.equal(
            target_mb.inner_field(builder, "form"),
            target_mb.aspect_call(builder, target_mb.xx(builder), other, "jgen_m", "form"),
        ),
        "jgebinding",
        [
            builder.let("els", target_mb.composite_parts(builder, target_mb.argument(builder, "argument"), "record")),
            builder.let("pm", take(0)),
            builder.let("pv", take(1)),
            builder.return_(
                builder.if_else(
                    form_is("set"),
                    piece(builder.module_builder.set(builder.field(borrow_parameter, "x"), value_parameter)),
                    builder.if_else(
                        form_is("pass"),
                        piece(
                            builder.call(
                                builder.lower(target_mb.inner_field(builder, "callee")),
                                builder.tuple(borrow_parameter, value_parameter),
                            )
                        ),
                        piece(
                            builder.sequence(
                                builder.let(
                                    "k",
                                    builder.module_builder.as_(
                                        builder.field(borrow_parameter, "x"),
                                        builder.lower(target_mb.inner_field(builder, "kept")),
                                    ),
                                ),
                                builder.module_builder.set(builder.use("k"), value_parameter),
                            )
                        ),
                    ),
                )
            ),
        ],
    )
    out.append(builder.let("gen_b", builder.define_function(builder.use("d"), "gen")))
    out.append(
        builder.function_implementation(
            builder.use("gen_b"),
            builder.record(*[entry(field, field_type) for field, field_type in fields]),
            builder.option_type_some(builder.module_builder.eval_value()),
            builder.module_builder.option_none_type(),
            builder.stage(
                target_mb.body(
                    builder,
                    builder.return_(
                        builder.call(
                            builder.eval_builtin("value_empty"),
                            builder.module_builder.as_(
                                target_mb.construct(
                                    builder,
                                    "jgen",
                                    *[entry(field, target_mb.argument(builder, field)) for field, _ in fields]
                                ),
                                target_mb.eval_type(builder),
                            ),
                        )
                    ),
                )
            ),
        )
    )
    out.append(builder.finish(builder.use("d")))
    out.append(builder.return_(builder.record(entry("gen", builder.field(builder.use("gen_b"), "func")))))
    return out
