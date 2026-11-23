"""js-const-test.atz (`lib`) and js-const-app-test.atz (`app`): constant data as js dependencies (`js.data_dep`). The
library makes a `Uint8Array` and an `Int32Array` (negative and 32-bit values) dependency and three function
dependencies reading them, two over the same bytes; the app imports the library, calls the functions and reads the
`Int32Array` in its own body too (tests/javascript/js-const-app-test.att runs it under node and checks that each
array is one module constant: defined once whatever uses it, every use that array). js-fail-data.atz
(js_fail_test.py) is a value out of its element type's range."""

from .. import target_mb as tm

BYTES = [1, 2, 250]
INTS = [-5, 70000, 2147483647, -2147483648]


def _jsf(builder, name):
    return builder.field(builder.use("js"), name)


def _def(builder, kind, *fields):
    return builder.call(_jsf(builder, kind), builder.record(*fields))


def _fn(builder, params, ret):
    return _def(builder, "fn", builder.entry("params", builder.tuple(*params)), builder.entry("ret", ret))


def _dep(builder, top, bind, params, ty_, code):
    """The function dependency `bind` (declared, then given the staged body `code`)."""
    declared = _def(
        builder,
        "func_declare",
        builder.entry("name", builder.string(bind)),
        builder.entry("params", builder.tuple(*[builder.string(n) for n in params])),
        builder.entry("ty", ty_),
    )
    top.append(builder.let(bind, declared))
    top.append(
        builder.let(
            bind,
            _def(
                builder,
                "func_impl",
                builder.entry("dep", builder.use(bind)),
                builder.entry("body", builder.stage(code)),
            ),
        )
    )


def _data(builder, top, bind, array, values):
    ints = builder.list_new(builder.module_builder.types_int(), *[builder.int_of(v) for v in values])
    dep = _def(
        builder,
        "data_dep",
        builder.entry("name", builder.string(bind)),
        builder.entry("ty", builder.field(_jsf(builder, array), "type")),
        builder.entry("values", ints),
    )
    top.append(builder.let(bind, dep))


def module(builder, part):
    top = [builder.let("js", builder.import_local("js", "js-es2020.atz"))]
    number = lambda: _jsf(builder, "number")  # noqa: E731
    lnum = lambda: builder.lower(_jsf(builder, "number"))  # noqa: E731
    if part == "lib":
        _data(builder, top, "bytes", "uint8array", BYTES)
        _data(builder, top, "ints", "int32array", INTS)
        _dep(
            builder,
            top,
            "byte_at",
            ["i"],
            _fn(builder, [number()], number()),
            builder.sequence(
                builder.return_(builder.call_method(builder.lower(builder.use("bytes")), "at", builder.use("i")))
            ),
        )
        _dep(
            builder,
            top,
            "bytes_len",
            [],
            _fn(builder, [], number()),
            builder.sequence(builder.return_(builder.field(builder.lower(builder.use("bytes")), "length"))),
        )
        _dep(
            builder,
            top,
            "int_at",
            ["i"],
            _fn(builder, [number()], number()),
            builder.sequence(
                builder.return_(builder.call_method(builder.lower(builder.use("ints")), "at", builder.use("i")))
            ),
        )
        exports = [builder.entry(n, builder.use(n)) for n in ["ints", "byte_at", "bytes_len", "int_at"]]
        top.append(builder.return_(builder.record(*exports)))
        return top
    top.append(builder.let("lib", builder.import_local("lib", "js-const-test.atz")))
    top.append(builder.let("m", builder.call(_jsf(builder, "new"), builder.tuple())))
    string = _jsf(builder, "string")
    for name, js_name, ty_ in [
        ("log", "console.log", _fn(builder, [string], _jsf(builder, "void"))),
        ("str", "String", _fn(builder, [number()], _jsf(builder, "string"))),
    ]:
        top.append(
            builder.let(
                name,
                _def(builder, "global_fn", builder.entry("name", builder.string(js_name)), builder.entry("ty", ty_)),
            )
        )

    def lib(name):
        return builder.lower(builder.field(builder.use("lib"), name))

    def log(label, n):
        text = builder.module_builder.operator_add(
            builder.module_builder.as_(builder.string(label + " "), builder.lower(_jsf(builder, "string"))),
            builder.call(builder.lower(builder.use("str")), n),
        )
        return builder.call(builder.lower(builder.use("log")), text)

    staged = builder.sequence(
        *[
            log("byte %d" % i, builder.call(lib("byte_at"), builder.module_builder.as_(builder.number(i), lnum())))
            for i in range(len(BYTES))
        ],
        log("bytes len", builder.call(lib("bytes_len"), builder.tuple())),
        *[
            log("int %d" % i, builder.call(lib("int_at"), builder.module_builder.as_(builder.number(i), lnum())))
            for i in range(len(INTS))
        ],
        # the app's own body reads the library's array: the module's one constant
        log("ints len", builder.field(lib("ints"), "length")),
        log("ints[1]", builder.call_method(lib("ints"), "at", builder.module_builder.as_(builder.number(1), lnum()))),
    )
    top.append(tm.module_must(builder, builder.call_method(builder.use("m"), "run", builder.stage(staged))))
    top.append(
        builder.let(
            "out",
            tm.module_must(
                builder,
                builder.call_method(
                    builder.use("m"), "render", builder.record(builder.entry("frames", builder.string("frames.json")))
                ),
            ),
        )
    )
    files = builder.map_new(
        builder.module_builder.types_string(),
        builder.call(builder.module_builder.types_array(), builder.module_builder.types_byte()),
        builder.entry(
            "main.js", builder.call(builder.module_builder.eval_str_utf8(), builder.field(builder.use("out"), "js"))
        ),
    )
    top.append(builder.return_(builder.call(builder.module_builder.builtin("dir"), files)))
    return top
