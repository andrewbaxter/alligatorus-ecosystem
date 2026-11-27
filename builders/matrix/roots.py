"""matrix-<target>-<case>.atz: one case of the matrix (spec.py, cases.py) on one target, through its kit; and for a
negative case, matrix-<target>-<case>-<check>-<types>.atz: one rejected check on one operand assignment.

The root stages each of the case's checks once per operand assignment of the set it runs over, calls it with its
operands and reports a failure through the kit when the check yields false. The case's functions are defined once per
type a check calls them with (`<function>_<type>`).

A rejected module stages its one check without reading its result: it must fail to build, and only rejecting the
rejected form may make it fail.

A kit is a module (`KITS`, by its table's target: kits.py holds each kit's table, its types and exclusions) with
`program(builder, matrix_file, declarations, functions, statements)`: the
root's expressions, with `declarations` (DeclarationInstance) and `functions` (FunctionInstance) defined and
`statements(body)` the checks, where a body (the context code is staged in) gives `type_(name)`, `boolean_type()`,
`matrix()`, `function(key)`, `declaration(key)` (the declaration's operand value), `declaration_type(key)` (its type),
`parameter(name)` (in a function body), `operands(name, record)` (statements naming an operand record several
checks share and a function making a use of it) and `fail(index, label)`. A member, parameter or return type is given as
`type_in(body)`, the type in that body. `declarations` are in definition order: each names only earlier ones, except
that any may name a struct, so a kit declares every struct by name (its type, fields not yet given) before defining any
declaration, then gives each struct its fields in its place in the order (a self-referential or mutually recursive
struct, through an option, needs this; spec.Declaration)."""

import collections
from collections import namedtuple

from . import cases, kit_dynamic, kit_glsl, kit_java, kit_js, kit_llvm, kits, spec, table

# `parameters`: (name, type_in); `return_type`: type_in or None; `call(body)`: the body's const function call; `valued`:
# the call yields the function's return value (else it is the body's statement and returns itself).
FunctionInstance = namedtuple("FunctionInstance", ["key", "parameters", "return_type", "call", "valued"])
# `kind`: spec.STRUCT, UNION, OPTION, INTERFACE or IMPLEMENTATION; `members`: (name, type_in or None: no payload); for
# an IMPLEMENTATION `interface` (the interface's key), `inner` (type_in) and `members` (method, call(body): the method
# body's const function call, with the object's inner value bound as `inner`).
DeclarationInstance = namedtuple("DeclarationInstance", ["key", "kind", "members", "interface", "inner"])

# The kit module of each kit's table, by target.
KITS = {
    kits.DYNAMIC.target: kit_dynamic,
    kits.LLVM.target: kit_llvm,
    kits.JS.target: kit_js,
    kits.GLSL.target: kit_glsl,
    kits.JAVA.target: kit_java,
}


def _function_key(name, type_name):
    return name + "_" + type_name


def _export(name, bad):
    return cases.bad_export(name) if bad else name


def _type_in(case, ref, type_name):
    """The `type_in(body)` of the type ref `ref` ("type", "boolean" or a declaration's name) for the type
    `type_name`."""
    if ref == "type":
        return lambda body: body.type_(type_name)
    if ref == "boolean":
        return lambda body: body.boolean_type()
    assert ref in {declaration.name for declaration in case.declarations}, ref
    return lambda body: body.declaration_type(_function_key(ref, type_name))


def _declaration_operands(builder, case, body, type_name):
    return [
        builder.entry(declaration.name, body.declaration(_function_key(declaration.name, type_name)))
        for declaration in case.declarations
    ]


def _function_instance(builder, case, function, type_name, bad):
    def call(body):
        operands = [
            builder.entry("type", body.type_(type_name)),
            builder.entry("boolean", body.boolean_type()),
        ] + _declaration_operands(builder, case, body, type_name)
        operands.extend(builder.entry(name, body.parameter(name)) for name, _ in function.parameters)
        operands.extend(
            builder.entry(callee, body.function(_function_key(callee, type_name))) for callee in function.calls
        )
        name = _export(cases.function_export(case.id, function), bad and function.bad)
        return builder.call(builder.field(body.matrix(), name), builder.record(*operands))

    return FunctionInstance(
        _function_key(function.name, type_name),
        [(name, _type_in(case, ref, type_name)) for name, ref in function.parameters],
        None if function.return_type is None else _type_in(case, function.return_type, type_name),
        call,
        function.return_type is not None and not function.block,
    )


def _declaration_instances(builder, case, runs):
    """Every declared type of the case once per type a check runs with, in declaration order (a declaration refers
    to earlier ones and to structs, declared first)."""
    type_names = []
    for _, assignment in runs:
        type_name = dict(assignment).get("type")
        if type_name not in type_names:
            type_names.append(type_name)
    return [
        _declaration_instance(builder, case, declaration, type_name)
        for type_name in type_names
        for declaration in case.declarations
    ]


def _declaration_instance(builder, case, declaration, type_name):
    key = _function_key(declaration.name, type_name)
    if declaration.kind != spec.IMPLEMENTATION:
        members = [(name, None if ref is None else _type_in(case, ref, type_name)) for name, ref in declaration.members]
        return DeclarationInstance(key, declaration.kind, members, None, None)

    def method(name):
        def call(body):
            operands = [builder.entry("type", body.type_(type_name)), builder.entry("inner", body.parameter("inner"))]
            return builder.call(
                builder.field(body.matrix(), cases.method_export(case.id, declaration.name, name)),
                builder.record(*operands),
            )

        return call

    members = [(name, method(name)) for name, _ in declaration.members]
    return DeclarationInstance(
        key,
        declaration.kind,
        members,
        _function_key(declaration.interface, type_name),
        _type_in(case, declaration.inner, type_name),
    )


def _runs(kit, case, only):
    """(check, assignment) pairs the root runs: every check on every assignment, or `only`."""
    if only is not None:
        return [only]
    return [(check, assignment) for check in case.checks for assignment in table.check_assignments(kit, check)]


def _function_instances(builder, case, runs, bad):
    """Every case function once per type a check calls it with, in case order."""
    functions = {function.name: function for function in case.functions}
    wanted = [
        (name, dict(assignment).get("type"))
        for check, assignment in runs
        for name in check.operands
        if name in functions
    ]
    out = []
    seen = set()
    while wanted:
        name, type_name = wanted.pop(0)
        if (name, type_name) in seen:
            continue
        seen.add((name, type_name))
        out.append(_function_instance(builder, case, functions[name], type_name, bad))
        wanted.extend((callee, type_name) for callee in functions[name].calls)
    return out


def _statements(builder, case, runs, bad):
    function_names = {function.name for function in case.functions}
    declaration_names = {declaration.name for declaration in case.declarations}

    def value(body, name, types):
        if name == "boolean":
            return body.boolean_type()
        if name in function_names:
            return body.function(_function_key(name, types["type"]))
        if name in declaration_names:
            return body.declaration(_function_key(name, types["type"]))
        if name == "constant":
            return builder.number(types["constant"])
        return body.type_(types[name])

    def operands_key(check, assignment):
        return tuple(check.operands), tuple(assignment)

    shared = collections.Counter(operands_key(check, assignment) for check, assignment in runs)

    def statements(body):
        out = []
        # an operand record several checks run with, named once (`body.operands`)
        named = {}
        for index, (check, assignment) in enumerate(runs, 1):
            types = dict(assignment)

            def record(check=check, types=types):
                return builder.record(*[builder.entry(name, value(body, name, types)) for name in check.operands])

            key = operands_key(check, assignment)
            if shared[key] > 1:
                if key not in named:
                    naming, named[key] = body.operands("operands_" + str(len(named) + 1), record)
                    out.extend(naming)
                record = named[key]
            call = builder.call(builder.field(body.matrix(), _export(check.name, bad and check.bad)), record())
            if bad:
                out.append(builder.sequence(call, builder.sequence()))
                continue
            label = " ".join([case.id, check.name] + [str(type_name) for _, type_name in assignment])
            out.append(builder.if_only(builder.not_(call), body.fail(index, label)))
        return out

    return statements


def module(builder, target, case_id, bad=None):
    """The root of a case, or with `bad` = (check name, assignment name) the rejected module of one check."""
    kit = next(candidate for candidate in kits.KITS if candidate.target == target)
    case = spec.case(case_id)
    only = None
    if bad is not None:
        check_name, assignment_name = bad
        check = next(candidate for candidate in case.checks if candidate.name == check_name)
        assignment = next(
            candidate
            for candidate in table.check_assignments(kit, check)
            if spec.assignment_name(candidate) == assignment_name
        )
        only = (check, assignment)
    runs = _runs(kit, case, only)
    return KITS[target].program(
        builder,
        cases.FILE,
        _declaration_instances(builder, case, runs),
        _function_instances(builder, case, runs, bad is not None),
        _statements(builder, case, runs, bad is not None),
    )
