"""good_ormning_pg_db_<case>.atz: one of the crate's postgres integration tests (pg_db_spec.py, `case_name`) on a real
database, an llvm app over executor_uv.atz, postgres_uv.atz and good_ormning_pg_uv.atz
(tests/ormning/good_ormning_pg_db_<case>.att runs it over tests/postgres/postgres_test.sh's temporary cluster).

One stage up (`built`) good_ormning_pg.atz builds the case's versions in order and, after each, the queries of that
version (the steps' and the migration callbacks') and the migration: constants at the top level.
good_ormning_pg_uv.atz's `queries` makes the coroutines over them, each query with the macro's parameter order as its
argument order (as the crate's macro passes it). Per checked query (an expectation reading outputs: `eq`, `unordered`,
`partial`) the top level asserts, as the app compiles, that the built query types every compared output as the spec's
`types` entry says (the Rust test's asserted type, pg_db_spec.py): host code matches the constant `built.query_<query>`
and compares each compared output's built `type` record with the spec's: the codec base of its primitive
(pg_uv.PRIMITIVE_BASES, so `auto` and `i64`, or `any_time` and `utctime_s`, are one), its custom type (a `ct:<id>`
expects the custom's rust name `integration_tests::<id>`, a primitive expects none), its `opt` and its `arr`; a mismatch
is the app's compile error `<case>: step <N> output <name>: built type <primitive>[ custom <name>][ opt][ arr], expected
<the same of the spec's>` (`module_fail`), so a build typing an output otherwise than the test asserts (an `i32` count,
a plain `sum`) fails to compile instead of passing on the value alone. The spec's type is also what the checks are
generated from (an optional output is matched as the option, a time one compared by its milliseconds): the build is
checked against the spec, never consulted for the checks' shape. A case
with migration callbacks has the app's callback coroutine `callback(version, connection)` (`(version_type,
postgres.connection_mut) -> void throws dynamic.error`, `version_type` the migration's enumeration from `versions`): a
`match` on the version with an arm per version of the case, awaiting that version's callback queries on `connection` in
order (the spec's callback steps are parameterless queries expected to succeed, so a failing one throws out of the
migration), given to `migration` as `callback_type.some(callback)`; a case without has `callback_type.none(())`.

The steps run in the coroutine `steps(connection)`, whose body is the staged block of the steps' statements (the builder
composes them; a `let` stays visible to the later ones). Parameters are made from the spec's values by their types
(text and bytes as owned byte vecs, borrowed by the call; a time (utctime_s, utctime_ms, any_time: the spec's
milliseconds since the epoch) the jiff `timestamp` of jiff_llvm.atz's `timestamp_from_millisecond`, its result union
matched around the statements using it, the `err` arm (milliseconds outside jiff's range) failing the case and skipping
them; `opt` an option, `arr` a vec); results are compared by the expected value's kind and the spec's output type
(integers and floats as untyped literals, booleans as `i1`, text and bytes byte by byte, a time by
`timestamp_as_millisecond` against the milliseconds; `("after", milliseconds)` a greater time); a `maybe_one` row's
checks are one statement matching the option once (a match consumes it), its `none` arm the failed check of the row. A
failed check prints `fail <case>: <what>` and counts; a step expected to fail runs in its own catch (`fail <case>: step
N succeeded`); any other dynamic error ends the case with `fail <case>: threw <kind>` (the dynamic error's kind,
pg_uv.ERROR_KINDS; sqlite_db_test.py's `threw`), a failed connection `fail <case>: connect`. The exit status is the
number of failures."""

from .. import target_builder
from ..source_builder import entry
from ..llvm.app import bytes_same
from ..llvm.kit import Kit
from ..postgres import client_test, client_uv
from ..root_mode import APP, platform_let, root_mode_finish
from ..uv import tasks
from . import pg, pg_uv, test_common
from . import pg_db_spec as spec
from .pg_test import Case

# the parameter primitives -> their llvm value type binding (text and bytes: the client's owned byte vec `buffer`)
PRIMITIVE_TYPES = {
    "i16": "type_i16",
    "i32": "type_i32",
    "i64": "type_i64",
    "auto": "type_i64",
    "u32": "type_u32",
    "f32": "type_f32",
    "f64": "type_f64",
    "bool": "type_i1",
}
TEXT_PRIMITIVES = ("str", "bytes")
# the time primitives: jiff timestamps, the spec's values milliseconds since the epoch
TIME_PRIMITIVES = ("utctime_s", "utctime_ms", "any_time")
# the spec's primitive names that differ from good_ormning_pg.atz's `type_prim` variants
GOOD_ORMNING_PRIMITIVES = {"str": "string"}
# the expectations reading the result's outputs (their compared outputs' types are asserted)
CHECKED = ("eq", "unordered", "partial")


class CaseDb(Case):
    """pg_test.py's case renderer, plus the query macro's forms the spec cases need (test_common.macro_expr)."""

    def expr(self, tree):
        return test_common.macro_expr(self, tree, Case.expr)


def _primitive(type_):
    """The base primitive of the spec type `type_` (a custom type's base)."""
    return dict(spec.CUSTOMS)[type_[0][3:]] if type_[0].startswith("ct:") else type_[0]


def _element_key(primitive):
    """The option/vec element binding suffix of a primitive's values (`option_<key>`, `vec_<key>`)."""
    if primitive in TIME_PRIMITIVES:
        raise ValueError("no case has an optional or array time parameter")
    return "buffer" if primitive in TEXT_PRIMITIVES else PRIMITIVE_TYPES[primitive].removeprefix("type_")


def _returns(query):
    """The spec query's outputs (the clauses' `returns`)."""
    return query[-2].get("returns", [])


def _output_names(outputs):
    """The names of the spec outputs `outputs` (`named`, or the aliased field of an `expr`)."""
    return [output[1] if output[0] == "named" else output[1][2] for output in outputs]


def _types(query, expect):
    """The spec types of the compared outputs of the checked expectation `expect`, {output index: type}: its `types`
    is a bare type when the query has one output, else `{output name: type}` naming exactly the compared outputs; None
    when nothing is compared (a maybe_one expected without row)."""
    outputs = _returns(query)
    kind, value, types = expect
    if types is None:
        if kind == "eq" and value is None and query[-1] == "maybe_one":
            return None
        raise ValueError(expect)
    if len(outputs) == 1:
        if not isinstance(types, tuple):
            raise ValueError(expect)
        return {0: types}
    rows = value if isinstance(value, list) else [value]
    if set(types) != {name for row in rows for name in row}:
        raise ValueError(expect)
    names = _output_names(outputs)
    return {names.index(name): type_ for name, type_ in types.items()}


def _spec_primitive(type_):
    """The good-ormning primitive (pg_uv.PRIMITIVE_BASES' key) of the spec type `type_`, and the custom type's rust name
    (None for a primitive)."""
    if type_[0].startswith("ct:"):
        custom_id = type_[0][3:]
        base = dict(spec.CUSTOMS)[custom_id]
        return GOOD_ORMNING_PRIMITIVES.get(base, base), "integration_tests::" + custom_id
    return GOOD_ORMNING_PRIMITIVES.get(type_[0], type_[0]), None


def _type_description(type_):
    """The spec type `type_` as the type check's message states one: `<primitive>[ custom <rust name>][ opt][ arr]`."""
    primitive, custom = _spec_primitive(type_)
    return (
        primitive + ("" if custom is None else " custom " + custom) + "".join(" " + modifier for modifier in type_[1:])
    )


def jiff_call(builder, name, argument):
    """The jiff_llvm.atz function `name` (the app's `jiff` import) called on `argument`."""
    return builder.call(builder.lower(builder.field(builder.use("jiff"), name)), argument)


def with_timestamp(builder, kit, milliseconds, binding, body, failed):
    """Statement: `body` (a staged statement) with `binding` bound to the jiff `timestamp` of the milliseconds since the
    epoch `milliseconds` (`timestamp_from_millisecond`, its result union matched: `body` is the `ok` arm); the `err` arm
    (`milliseconds` outside jiff's range) runs the statement `failed` instead. (A valueless `return` is no control end
    in a valued match, so the conversion encloses its use rather than yielding the timestamp.)"""
    made = jiff_call(builder, "timestamp_from_millisecond", kit.number(milliseconds, "type_i64"))
    return builder.match_of(
        made,
        binding,
        None,
        ("ok", builder.sequence(body, builder.sequence())),
        ("err", builder.sequence(failed, builder.sequence())),
    )


def milliseconds_of(builder, timestamp):
    """The milliseconds since the epoch of the jiff `timestamp` `timestamp`."""
    return jiff_call(builder, "timestamp_as_millisecond", timestamp)


def _queries(case):
    """The case's queries: [(name, version, query, step index or None)]: the query steps' `step_<i>`, the migration
    callbacks' `callback_<version>_<j>`."""
    out = []
    for step_index, step in enumerate(case["steps"]):
        if step[0] == "query":
            out.append(("step_" + str(step_index), step[1], step[2], step_index))
        elif step[0] == "migrate":
            for number, steps in sorted(step[1].items()):
                for j, callback_step in enumerate(steps):
                    if (
                        callback_step[0] != "query"
                        or callback_step[1] != number
                        or callback_step[3]
                        or callback_step[4] != ("ok",)
                    ):
                        raise ValueError("a callback step that is not a parameterless query expected to succeed")
                    out.append(("callback_" + str(number) + "_" + str(j), number, callback_step[2], None))
    return out


def build_block(builder, renderer, versions, queries, functions=()):
    """The block (one stage up) making `{query_<query>: query_res, ..., migration: migration_res}` (the build results)
    with the case renderer `renderer`: the `versions` (number, ops pairs) built in order and, after each, the `queries`
    (name, version number, query triples) of that version; `migration` the migration of all the versions; and the
    module functions `functions` (`test_common.functions`' specs) the record carries."""
    use = builder.use
    block = [builder.let("versions", builder.call_method(test_common.versions_type(renderer), "new", builder.tuple()))]
    for number, ops in versions:
        block += renderer.version(ops, "version")
        block.append(
            builder.push(
                use("versions"),
                builder.tuple(
                    builder.module_builder.as_(builder.number(number), builder.module_builder.types_long()),
                    use("version"),
                ),
            )
        )
        for name, query_version, query in queries:
            if query_version == number:
                block.append(
                    builder.let(
                        "query_" + name,
                        builder.call(
                            renderer.library("build_query"), builder.tuple(use("version"), renderer.query(query))
                        ),
                    )
                )
    block.append(builder.let("migration", builder.call(renderer.library("migrate"), use("versions"))))
    block.append(
        builder.return_(
            builder.record(
                *[entry("query_" + name, use("query_" + name)) for name, _, _ in queries],
                entry("migration", use("migration")),
                *[entry(function[0], use(function[0])) for function in functions],
            )
        )
    )
    return builder.sequence(
        builder.let("library", builder.import_local("library", pg.FILE)),
        *renderer.module_aliases([*(test_common.functions(renderer, functions) if functions else []), *block]),
    )


def _output_type_check_body(renderer, argument):
    """Asserts, as the app compiles, that the output `argument.index` of the built query `argument.result` is typed as
    the spec says: its codec base `argument.base` (pg_uv.PRIMITIVE_BASES' value of the primitive), its custom type's
    rust name `argument.custom` (none for a primitive) and its `opt`/`arr` flags; else the compile error
    `<argument.what><the built type>, expected <argument.expected>` at `argument.loc`. A failed build has no outputs
    (`queries` reports it)."""
    builder = renderer.builder
    use = builder.use
    built_type = builder.field(use("built_type"), "type")
    built_prim = builder.field(use("built_type"), "type", "type")
    built_custom = builder.field(use("built_type"), "type", "custom")
    has_custom = builder.field(built_custom, "is_some")
    custom = builder.field(argument, "custom")
    base = builder.match_of(
        built_prim,
        "__primitive",
        None,
        *[(primitive_name, renderer.text(codec_base)) for primitive_name, codec_base in pg_uv.PRIMITIVE_BASES.items()],
    )
    custom_fits = builder.if_else(
        builder.field(custom, "is_some"),
        target_builder.and_bool(
            builder, has_custom, builder.equal(builder.field(built_custom, "value"), builder.field(custom, "value"))
        ),
        builder.not_(has_custom),
    )

    def flag(key):
        return builder.if_else(
            builder.field(argument, key), builder.field(built_type, key), builder.not_(builder.field(built_type, key))
        )

    fits = target_builder.and_bool(
        builder,
        builder.equal(base, builder.field(argument, "base")),
        target_builder.and_bool(builder, custom_fits, target_builder.and_bool(builder, flag("opt"), flag("arr"))),
    )
    built = builder.concatenate(
        builder.match_of(
            built_prim,
            "__primitive",
            None,
            *[(primitive_name, renderer.text(primitive_name)) for primitive_name in pg_uv.PRIMITIVE_BASES],
        ),
        builder.if_else(
            has_custom,
            builder.concatenate(renderer.text(" custom "), builder.field(built_custom, "value")),
            renderer.text(""),
        ),
        builder.if_else(builder.field(built_type, "opt"), renderer.text(" opt"), renderer.text("")),
        builder.if_else(builder.field(built_type, "arr"), renderer.text(" arr"), renderer.text("")),
    )
    message = builder.concatenate(
        builder.field(argument, "what"), built, renderer.text(", expected "), builder.field(argument, "expected")
    )
    return builder.match_of(
        builder.field(argument, "result"),
        "built_query",
        None,
        (
            "ok",
            builder.sequence(
                builder.let(
                    "built_type",
                    builder.call_method(
                        builder.field(use("built_query"), "returns"), "get", builder.field(argument, "index")
                    ),
                ),
                builder.if_only(
                    builder.not_(fits), target_builder.module_fail(builder, builder.field(argument, "loc"), message)
                ),
            ),
        ),
        ("err", builder.sequence()),
    )


def _output_type_check_function(builder, renderer):
    """The spec (`test_common.functions`) of `output_type_check{loc, result, index, base, custom, opt, arr, what,
    expected}` (`_output_type_check_body`)."""
    module_builder = builder.module_builder
    string_type = renderer.string_type()
    bool_type = module_builder.types_bool()
    return [
        (
            "output_type_check",
            builder.record(
                entry("loc", builder.types_loc()),
                entry("result", renderer.library("query_res", "type")),
                entry("index", module_builder.types_int()),
                entry("base", string_type),
                entry("custom", renderer.option_type(string_type)),
                entry("opt", bool_type),
                entry("arr", bool_type),
                entry("what", string_type),
                entry("expected", string_type),
            ),
            None,
            target_builder.errors_type(builder),
            lambda argument: _output_type_check_body(renderer, argument),
        )
    ]


def _type_checks(builder, case, step_index, name, output_names, types):
    """Top-level statements asserting, as the app compiles, that the built query `built.query_<name>` (step
    `step_index`) types the compared outputs `types` ({output index: spec type}) as the spec says (the docstring's
    check: codec base, custom type, `opt`, `arr`: `built.output_type_check`); `output_names` the output names."""
    use = builder.use
    loc = builder.call(builder.eval_builtin("expr_loc"), builder.stage(builder.sequence()))
    checks = []
    for j, type_ in sorted(types.items()):
        primitive, custom = _spec_primitive(type_)
        checks.append(
            builder.call(
                builder.field(use("built"), "output_type_check"),
                builder.record(
                    entry("loc", loc),
                    entry("result", builder.field(use("built"), "query_" + name)),
                    entry("index", builder.int_of(j)),
                    entry("base", builder.string_constant(pg_uv.PRIMITIVE_BASES[primitive])),
                    entry(
                        "custom",
                        (
                            builder.option_none(builder.module_builder.types_string())
                            if custom is None
                            else builder.option_some(
                                builder.module_builder.types_string(), builder.string_constant(custom)
                            )
                        ),
                    ),
                    entry(
                        "opt",
                        builder.module_builder.as_(
                            builder.boolean("opt" in type_[1:]), builder.module_builder.types_bool()
                        ),
                    ),
                    entry(
                        "arr",
                        builder.module_builder.as_(
                            builder.boolean("arr" in type_[1:]), builder.module_builder.types_bool()
                        ),
                    ),
                    entry(
                        "what",
                        builder.string_constant(
                            case + ": step " + str(step_index) + " output " + output_names[j] + ": built type "
                        ),
                    ),
                    entry("expected", builder.string_constant(_type_description(type_))),
                ),
            )
        )
    return checks


class _Steps:
    """The staged statements of the steps' body (`statements`, in order) and the constant texts they use."""

    def __init__(self, builder, kit, io, top, case):
        self.builder = builder
        self.kit = kit
        self.io = io
        self.top = top
        self.case = case
        self.statements = []
        self.texts = {}
        self.fail_defined = False
        # the list `append` appends to
        self.into = self.statements

    def nested(self, make):
        """The statements `make()` pushes, as one block."""
        outer, self.into = self.into, []
        make()
        block = self.builder.sequence(*self.into)
        self.into = outer
        return block

    def text(self, value):
        """The text dependency of `value` (str or bytes, ASCII)."""
        value = value.decode("ascii") if isinstance(value, bytes) else value
        value.encode("ascii")
        if value not in self.texts:
            self.texts[value] = "literal_" + str(len(self.texts))
            self.kit.text(self.top, self.texts[value], value)
        return self.texts[value]

    def append(self, *statements):
        """Statements of the body (a `let` stays visible to the later ones)."""
        self.into.extend(statements)

    def failed(self, what):
        """Prints `fail <case>: <what>` and counts it (the app's `fail(message)`, defined at its first use)."""
        kit = self.kit
        if not self.fail_defined:
            self.fail_defined = True
            fails = kit.at(kit.global_pointer("fails"))
            kit.dependency(
                self.top,
                "fail",
                ["message"],
                ["type_pointer_u8"],
                "type_void",
                kit.library_call("libc", "puts", self.builder.use("message")),
                kit.set(fails, kit.add(fails, self.builder.number(1))),
            )
        return kit.call("fail", kit.c_string(self.text("fail " + self.case + ": " + what)))

    def check(self, condition, what):
        return self.kit.if_(self.builder.not_(condition), self.failed(what))

    def threw(self, error):
        """Prints `fail <case>: threw <kind>` for the dynamic error `error` (`dynamic.error`) and counts it."""
        arms = [
            (kind, self.builder.sequence(self.failed("threw " + kind), self.builder.sequence()))
            for kind in pg_uv.ERROR_KINDS
        ]
        return self.builder.match_of(error, "__kind", None, *arms)

    def boolean(self, value):
        return self.builder.module_builder.as_(self.builder.boolean(value), self.kit.lower_use("type_i1"))

    def is_some(self, option, condition=None):
        """Whether the option `option` holds a value (`__present`, with `condition(__present)` when given)."""
        builder = self.builder
        some = self.boolean(True) if condition is None else condition(builder.use("__present"))
        return builder.match_of(option, "__present", None, ("some", some), ("none", self.boolean(False)))

    def is_none(self, option):
        return self.builder.match_of(
            option, "__present", None, ("some", self.boolean(False)), ("none", self.boolean(True))
        )

    def same(self, value, want, type_):
        """Whether the output value `value` of the spec type `type_` is the spec value `want` (not None), or for
        `("after", milliseconds)` a later time (a time is compared by its milliseconds)."""
        builder = self.builder
        if _primitive(type_) in TIME_PRIMITIVES:
            if isinstance(want, tuple) and want[0] == "after":
                return self.kit.greater(milliseconds_of(builder, value), builder.number(want[1]))
            return builder.equal(milliseconds_of(builder, value), builder.number(want))
        if isinstance(want, bool):
            return builder.equal(value, self.boolean(want))
        if isinstance(want, (int, float)):
            return builder.equal(value, builder.number(want))
        if isinstance(want, (str, bytes)):
            return bytes_same(builder, self.kit.lower_use, value, want)
        raise ValueError(want)

    def output(self, type_, value, want, what, guard):
        """The check of the output value `value` of the spec type `type_` against `want` (None: NULL), as the type is
        optional or not; `guard(statement)` the statement in its context (reaching the row)."""
        if "arr" in type_[1:]:
            raise ValueError(type_)
        optional = "opt" in type_[1:]
        if want is None:
            statement = (
                self.check(self.is_none(value), what + " null") if optional else self.failed(what + " is not null")
            )
        elif optional:
            statement = self.check(self.is_some(value, lambda value: self.same(value, want, type_)), what)
        else:
            statement = self.check(self.same(value, want, type_), what)
        self.append(guard(statement))


def _argument(builder, kit, steps, out, times, binding, what, type_, value):
    """The argument `value` (a spec value) of the spec type `type_`: the staged expression, its lets onto `out`; a
    time's `(binding, milliseconds, what)` onto `times` (bound by `_with_times` around the statements using it, `what`
    naming it in a failure)."""
    primitive = _primitive(type_)
    modifiers = type_[1:]
    use = builder.use

    def scalar(value):
        if primitive in TEXT_PRIMITIVES:
            return steps.io.text_buffer(steps.text(value))
        if primitive in TIME_PRIMITIVES:
            times.append((binding, value, what))
            return use(binding)
        if primitive == "bool":
            return steps.boolean(value)
        return kit.number(value, PRIMITIVE_TYPES[primitive])

    def library_member(kind, member):
        return builder.lower(builder.field(use(kind + "_" + _element_key(primitive)), member))

    if modifiers == ():
        if primitive not in TEXT_PRIMITIVES:
            return scalar(value)
        out.append(builder.let(binding, scalar(value)))
    elif modifiers == ("opt",):
        made = (
            builder.call(library_member("option", "none"), builder.tuple())
            if value is None
            else builder.call(library_member("option", "some"), scalar(value))
        )
        out.append(builder.let(binding, made))
    elif modifiers == ("arr",):
        out.append(builder.let(binding, builder.call(library_member("vec", "new"), builder.tuple())))
        out += [builder.call(builder.field(use(binding), "push"), scalar(element)) for element in value]
    else:
        raise ValueError(type_)
    return use(binding)


def _row_checks(steps, step_index, query, types, row, value, guard):
    """The checks of the row value `value` against the spec row `row` (`{output: value}`, or the value of a one-output
    query; for `partial` `{output: ("eq", value) | ("after", milliseconds)}`), `types` the compared outputs' spec types
    by index."""
    builder = steps.builder
    outputs = _returns(query)
    where = "step " + str(step_index)
    if len(outputs) == 1:
        steps.output(types[0], value, row, where, guard)
        return
    names = _output_names(outputs)
    for name, want in row.items():
        steps.output(types[names.index(name)], builder.field(value, name), want, where + " " + name, guard)


def _with_times(builder, kit, steps, times, body):
    """The statements `body()` pushes, each time parameter of `times` (`_argument`'s `(binding, milliseconds, what)`)
    bound around them (`with_timestamp`, nested in order; a failed conversion fails the case and skips them)."""
    if not times:
        body()
        return
    binding, milliseconds, what = times[0]
    inner = steps.nested(lambda: _with_times(builder, kit, steps, times[1:], body))
    failed = steps.failed(what + " outside jiff's timestamp range")
    steps.append(with_timestamp(builder, kit, milliseconds, binding, inner, failed))


def _query_step(builder, kit, steps, step_index, step):
    """The statements of the query step `step_index`."""
    _, _, query, parameters, expect = step
    prefix_statements = []
    times = []
    arguments = [
        _argument(
            builder,
            kit,
            steps,
            prefix_statements,
            times,
            "argument_%d_%d" % (step_index, j),
            "step %d parameter %d" % (step_index, j),
            type_,
            value,
        )
        for j, (_, type_, value) in enumerate(parameters)
    ]
    steps.append(*prefix_statements)
    _with_times(
        builder, kit, steps, times, lambda: _query_run(builder, kit, steps, step_index, query, arguments, expect)
    )


def _query_run(builder, kit, steps, step_index, query, arguments, expect):
    """The statements running the query step `step_index` on the arguments `arguments` and checking its result by
    `expect`."""
    use = builder.use
    call = builder.call(
        builder.lower(builder.field(use("queries"), "step_" + str(step_index), "call")),
        builder.tuple(use("connection"), *arguments) if arguments else use("connection"),
    )
    result_count = query[-1]
    where = "step " + str(step_index)
    result_binding = "result_" + str(step_index)
    kind = expect[0]
    if kind == "fail":
        statement = call if result_count == "none" else builder.let(result_binding, call)
        steps.append(
            builder.module_builder.try_catch_finally(
                builder.sequence(statement, steps.failed(where + " succeeded"), builder.sequence()),
                ("__error", builder.lower(builder.field(use("dynamic"), "error")), builder.sequence()),
                None,
            )
        )
        return
    if result_count == "none":
        if expect != ("ok",):
            raise ValueError(expect)
        steps.append(call)
        return
    steps.append(builder.let(result_binding, call))
    result = use(result_binding)
    # the compared outputs' spec types (nothing is compared by `ok`, `len`, `some` and a maybe_one without row)
    types = _types(query, expect) if kind in CHECKED else None

    def plain(statement):
        return statement

    def at(index):
        return builder.call(builder.field(result, "at"), kit.number(index, "type_usize"))

    def rows_of(count):
        """The many result's row count checked to be `count`: the guard of the row checks."""
        ok_binding = "rows_ok_" + str(step_index)
        steps.append(
            builder.let(ok_binding, builder.equal(builder.field(result, "len"), builder.number(count))),
            steps.check(use(ok_binding), where + " " + str(count) + " rows"),
        )
        return lambda statement: kit.if_(use(ok_binding), statement)

    if kind == "ok":
        return
    if kind == "len":
        steps.append(
            steps.check(
                builder.equal(builder.field(result, "len"), builder.number(expect[1])),
                where + " " + str(expect[1]) + " rows",
            )
        )
        return
    if kind == "some":
        steps.append(steps.check(steps.is_some(result), where + " a row"))
        return
    if kind == "unordered":
        guard = rows_of(len(expect[1]))
        type_ = types[0]
        optional = "opt" in type_[1:]
        for want in sorted(set(expect[1]), key=repr):
            count = sum(1 for expected in expect[1] if expected == want)
            count_binding = "count_" + str(step_index)
            what = where + " " + str(count) + " of " + repr(want)

            def matches(value, want=want):
                if want is None:
                    return steps.is_none(value) if optional else steps.boolean(False)
                return (
                    steps.is_some(value, lambda checked: steps.same(checked, want, type_))
                    if optional
                    else steps.same(value, want, type_)
                )

            increment = builder.module_builder.set(use(count_binding), kit.add(use(count_binding), builder.number(1)))
            steps.append(
                builder.let(count_binding, kit.number(0, "type_i32")),
                guard(builder.sequence(*[kit.if_(matches(at(i)), increment) for i in range(len(expect[1]))])),
                steps.check(builder.equal(use(count_binding), builder.number(count)), what),
            )
        return
    if kind == "partial":
        rows = [{name: check[1] if check[0] == "eq" else check for name, check in row.items()} for row in expect[1]]
    elif kind == "eq":
        rows = expect[1]
    else:
        raise ValueError(expect)
    if result_count == "one":
        if kind == "partial" and len(rows) != 1:
            raise ValueError(expect)
        _row_checks(steps, step_index, query, types, rows[0] if kind == "partial" else rows, result, plain)
    elif result_count == "maybe_one":
        if kind != "eq":
            raise ValueError(expect)
        if rows is None:
            steps.append(steps.check(steps.is_none(result), where + " no row"))
            return
        # one match reading the row (the option is matched once: a match consumes it)
        checks = steps.nested(lambda: _row_checks(steps, step_index, query, types, rows, use("__row"), plain))
        arms = [
            ("some", builder.sequence(checks, builder.sequence())),
            ("none", builder.sequence(steps.failed(where + " a row"), builder.sequence())),
        ]
        steps.append(builder.match_of(result, "__row", None, *arms))
    elif result_count == "many":
        guard = rows_of(len(rows))
        for i, row in enumerate(rows):
            _row_checks(steps, step_index, query, types, row, at(i), guard)
    else:
        raise ValueError(result_count)


def module(builder, case_name):
    (case,) = [candidate for candidate in spec.CASES if candidate["name"] == case_name]
    name = case["name"]
    kit = Kit(builder)
    renderer = CaseDb(builder)
    use = builder.use
    top = []
    kit.bind(top)
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, kit, top)
    top.append(builder.let("vec", builder.import_local("vec", "vec_llvm.atz")))
    top.append(builder.let("option", builder.import_local("option", "option_llvm.atz")))
    top.append(builder.let("jiff", builder.import_local("jiff", "jiff_llvm.atz")))
    for query_name, text in [
        ("string_path", "sock/.s.PGSQL.5432"),
        ("string_user", "at"),
        ("string_database", "postgres"),
        ("string_empty", ""),
    ]:
        kit.text(top, query_name, text)
    kit.global_zeroed(top, "fails", "type_i32")
    client_test.postgres_let(builder, top, client_uv.FILE)
    queries = _queries(case)
    top.append(
        builder.let(
            "built",
            builder.lower(
                build_block(
                    builder,
                    renderer,
                    case["versions"],
                    [query_entry[:3] for query_entry in queries],
                    _output_type_check_function(builder, renderer),
                )
            ),
        )
    )
    top.append(builder.let("good_ormning_pg_uv", builder.import_local("good_ormning_pg_uv", pg_uv.FILE)))
    top.append(
        builder.let("dynamic", builder.call(builder.field(use("good_ormning_pg_uv"), "dynamic"), use("postgres")))
    )
    # the macro's parameter order (the order of the query function's arguments)
    parameters = {
        query_name: [] if step_index is None else case["steps"][step_index][3]
        for query_name, _, _, step_index in queries
    }
    query_entries = builder.record(
        *[
            entry(
                query_name,
                builder.record(
                    entry("query", builder.field(use("built"), "query_" + query_name)),
                    entry(
                        "order",
                        builder.tuple(
                            *[builder.string(parameter_name) for parameter_name, _, _ in parameters[query_name]]
                        ),
                    ),
                ),
            )
            for query_name, _, _, _ in queries
        ]
    )
    top.append(
        builder.let(
            "queries",
            builder.call(
                builder.field(use("good_ormning_pg_uv"), "queries"),
                builder.record(entry("dynamic", use("dynamic")), entry("queries", query_entries)),
            ),
        )
    )
    # the compared outputs' types asserted against the build
    for query_name, _, query, step_index in queries:
        expect = None if step_index is None else case["steps"][step_index][4]
        types = _types(query, expect) if expect is not None and expect[0] in CHECKED else None
        if types is not None:
            top += _type_checks(builder, name, step_index, query_name, _output_names(_returns(query)), types)
    top.append(
        builder.let(
            "version_type",
            builder.call(
                builder.field(use("good_ormning_pg_uv"), "versions"), builder.field(use("built"), "migration")
            ),
        )
    )
    # the types the parameters are made of
    for key, element in [
        ("i32", use("type_i32")),
        ("i64", use("type_i64")),
        ("buffer", builder.field(use("postgres"), "buffer")),
    ]:
        top.append(builder.let("option_" + key, builder.call(builder.field(use("option"), "type"), element)))
        top.append(builder.let("vec_" + key, builder.call(builder.field(use("vec"), "type"), element)))
    # the migration callback: the app's coroutine over the version and the transaction's connection, an arm per
    # version awaiting its callback queries
    callbacks = {}
    for query_name, query_version, _, step_index in queries:
        if step_index is None:
            callbacks.setdefault(query_version, []).append(query_name)
    callback_type = builder.field(use("good_ormning_pg_uv"), "callback_type")
    if callbacks:
        top.append(
            builder.let(
                "callback_function_type",
                builder.call(
                    kit.llvm("function_throws"),
                    builder.record(
                        entry(
                            "parameters",
                            builder.tuple(use("version_type"), builder.field(use("postgres"), "connection_mut")),
                        ),
                        entry("return_type", use("type_void")),
                        entry("throws", builder.field(use("dynamic"), "error")),
                    ),
                ),
            )
        )
        arms = [
            (
                "version_" + str(number),
                builder.sequence(
                    *[
                        builder.call(
                            builder.lower(builder.field(use("queries"), query_name, "call")), use("connection")
                        )
                        for query_name in callbacks.get(number, [])
                    ]
                ),
            )
            for number, _ in case["versions"]
        ]
        tasks.coroutine(
            builder,
            kit,
            top,
            "callback",
            ["version", "connection"],
            "callback_function_type",
            builder.match_of(use("version"), "__unused", None, *arms),
            spawned=False,
        )
        callback = builder.call_method(callback_type, "some", use("callback"))
    else:
        callback = builder.call_method(callback_type, "none", builder.tuple())
    top.append(
        builder.let(
            "migration",
            builder.call(
                builder.field(use("good_ormning_pg_uv"), "migration"),
                builder.record(
                    entry("dynamic", use("dynamic")),
                    entry("migration", builder.field(use("built"), "migration")),
                    entry("version", use("version_type")),
                    entry("callback", callback),
                ),
            ),
        )
    )
    io = tasks.Io(builder, kit, loop="loop")
    steps = _Steps(builder, kit, io, top, name)
    for step_index, step in enumerate(case["steps"]):
        if step[0] == "migrate":
            steps.append(
                builder.call(builder.lower(builder.field(use("migration"), "migrate", "call")), use("connection"))
            )
        elif step[0] == "sql":
            text_binding = "text_" + str(step_index)
            steps.append(
                builder.let(text_binding, io.text_buffer(steps.text(step[1]))),
                builder.module_builder.try_catch_finally(
                    builder.sequence(
                        builder.let(
                            "__query_result",
                            builder.call(
                                builder.lower(builder.field(use("postgres"), "query", "call")),
                                builder.tuple(use("connection"), use(text_binding)),
                            ),
                        ),
                        builder.sequence(),
                    ),
                    (
                        "__error",
                        builder.lower(builder.field(use("postgres"), "error")),
                        steps.failed("step " + str(step_index) + " threw"),
                    ),
                    None,
                ),
            )
        else:
            _query_step(builder, kit, steps, step_index, step)
    top.append(
        builder.let(
            "steps_function_type",
            builder.call(
                kit.llvm("function_throws"),
                builder.record(
                    entry("parameters", builder.tuple(builder.field(use("postgres"), "connection_mut"))),
                    entry("return_type", use("type_void")),
                    entry("throws", builder.field(use("dynamic"), "error")),
                ),
            ),
        )
    )
    tasks.coroutine(
        builder,
        kit,
        top,
        "steps",
        ["connection"],
        "steps_function_type",
        builder.sequence(*steps.statements),
        spawned=False,
    )
    top.append(builder.let("type_loop", builder.field(builder.use("executor"), "loop")))
    top.append(builder.let("checks_function_type", kit.function_type(["type_loop"], "type_void")))
    top.append(builder.let("main_function_type", kit.function_type([], "type_i32")))
    connect = builder.call(
        builder.lower(builder.field(use("postgres"), "connect", "call")),
        builder.tuple(use("loop"), use("text_path"), use("text_user"), use("text_database"), use("text_password")),
    )
    checks = builder.module_builder.try_catch_finally(
        builder.sequence(
            builder.let("text_path", io.text_buffer("string_path")),
            builder.let("text_user", io.text_buffer("string_user")),
            builder.let("text_database", io.text_buffer("string_database")),
            builder.let("text_password", io.text_buffer("string_empty")),
            builder.let("connection", connect),
            builder.module_builder.try_catch_finally(
                builder.sequence(
                    builder.call(builder.lower(builder.field(use("steps"), "call")), use("connection")),
                    builder.sequence(),
                ),
                ("__error", builder.lower(builder.field(use("dynamic"), "error")), steps.threw(use("__error"))),
                None,
            ),
            builder.call(builder.lower(builder.field(use("postgres"), "close", "call")), use("connection")),
            builder.sequence(),
        ),
        ("__error", builder.lower(builder.field(use("postgres"), "error")), steps.failed("connect")),
        None,
    )
    tasks.coroutine(builder, kit, top, "checks", ["loop"], "checks_function_type", checks)
    body = tasks.main_body(
        builder,
        kit,
        kit.set(kit.at(kit.global_pointer("fails")), kit.number(0, "type_i32")),
        builder.let("group", io.executor_call("group", kit.number(1, "type_i32"))),
        builder.let("loop_0", io.executor_call("loop_at", use("group"), kit.number(0, "type_i32"))),
        tasks.spawn(builder, kit, "checks", use("loop_0"), io.executor_call("loop_clone", use("loop_0"))),
        builder.let("left", io.executor_call("run", use("group"))),
        builder.module_builder.return_to("main", kit.add(builder.use("left"), kit.at(kit.global_pointer("fails")))),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    entry("module", builder.use("llvm_module")),
                    entry("parameters", builder.tuple()),
                    entry("type", builder.use("main_function_type")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
