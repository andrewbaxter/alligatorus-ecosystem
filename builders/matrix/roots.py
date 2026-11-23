"""matrix-<target>-<case>.atz: one case of the matrix (spec.py, cases.py) on one target, through its kit; and for a
negative case, matrix-<target>-<case>-<check>-<types>.atz: one rejected check on one op assignment.

The root stages each of the case's checks once per op assignment of the set it runs over, calls it with its ops
and reports a failure through the kit when the check yields false. The case's functions are defined once per type
a check calls them with (`<fn>_<type>`).

A rejected module stages its one check without reading its result: it must fail to build, and only rejecting the
rejected form may make it fail.

A kit is a module (`KITS`, by its table's target: kits.py holds each kit's table, its types and exclusions) with
`program(e, matrix_file, decls, fns, stmts)`: the
root's expressions, with `decls` (DeclInst) and `fns` (FnInst) defined and `stmts(body)` the checks, where a body
(the context code is staged in) gives `ty(name)`, `bool_t()`, `matrix()`, `fn(key)`, `decl(key)` (the
declaration's op value), `decl_type(key)` (its type), `param(name)` (in a function body) and `fail(index, label)`.
A member, parameter or return type is given as `ty(body)`, the type in that body. `decls` are in definition order:
each names only earlier ones, except that any may name a struct, so a kit declares every struct by name (its type,
fields not yet given) before defining any declaration, then gives each struct its fields in its place in the order
(a self-referential or mutually recursive struct, through an option, needs this; spec.Decl)."""

from collections import namedtuple

from . import cases, kit_dynamic, kit_glsl, kit_js, kit_llvm, kits, spec, table

# `params`: (name, ty); `ret`: ty or None; `call(body)`: the body's const function call; `valued`: the call yields
# the function's return value (else it is the body's statement and returns itself).
FnInst = namedtuple("FnInst", ["key", "params", "ret", "call", "valued"])
# `kind`: spec.STRUCT, UNION, OPTION, IFACE or IMPL; `members`: (name, ty or None: no payload); for an IMPL
# `iface` (the interface's key), `inner` (ty) and `members` (method, call(body): the method body's const function
# call, with the object's inner value bound as `inner`).
DeclInst = namedtuple("DeclInst", ["key", "kind", "members", "iface", "inner"])

# The kit module of each kit's table, by target.
KITS = {
    kits.DYNAMIC.target: kit_dynamic,
    kits.LLVM.target: kit_llvm,
    kits.JS.target: kit_js,
    kits.GLSL.target: kit_glsl,
}


def _fn_key(name, t):
    return name + "_" + t


def _export(name, bad):
    return cases.bad_export(name) if bad else name


def _ty(case, ref, t):
    """The `ty(body)` of the type ref `ref` ("t", "b" or a declaration's name) for the type `t`."""
    if ref == "t":
        return lambda body: body.ty(t)
    if ref == "b":
        return lambda body: body.bool_t()
    assert ref in {d.name for d in case.decls}, ref
    return lambda body: body.decl_type(_fn_key(ref, t))


def _decl_ops(builder, case, body, t):
    return [builder.entry(d.name, body.decl(_fn_key(d.name, t))) for d in case.decls]


def _fn_inst(builder, case, fn, t, bad):
    def call(body):
        ops = [builder.entry("t", body.ty(t)), builder.entry("b", body.bool_t())] + _decl_ops(builder, case, body, t)
        ops.extend(builder.entry(name, body.param(name)) for name, _ in fn.params)
        ops.extend(builder.entry(callee, body.fn(_fn_key(callee, t))) for callee in fn.calls)
        name = _export(cases.fn_export(case.id, fn), bad and fn.bad)
        return builder.call(builder.field(body.matrix(), name), builder.record(*ops))

    return FnInst(
        _fn_key(fn.name, t),
        [(name, _ty(case, ref, t)) for name, ref in fn.params],
        None if fn.ret is None else _ty(case, fn.ret, t),
        call,
        fn.ret is not None and not fn.block,
    )


def _decl_insts(builder, case, runs):
    """Every declared type of the case once per type a check runs with, in declaration order (a declaration refers
    to earlier ones and to structs, declared first)."""
    ts = []
    for _, a in runs:
        t = dict(a).get("t")
        if t not in ts:
            ts.append(t)
    return [_decl_inst(builder, case, d, t) for t in ts for d in case.decls]


def _decl_inst(builder, case, d, t):
    key = _fn_key(d.name, t)
    if d.kind != spec.IMPL:
        members = [(name, None if ref is None else _ty(case, ref, t)) for name, ref in d.members]
        return DeclInst(key, d.kind, members, None, None)

    def method(name):
        def call(body):
            ops = [builder.entry("t", body.ty(t)), builder.entry("inner", body.param("inner"))]
            return builder.call(
                builder.field(body.matrix(), cases.method_export(case.id, d.name, name)), builder.record(*ops)
            )

        return call

    members = [(name, method(name)) for name, _ in d.members]
    return DeclInst(key, d.kind, members, _fn_key(d.iface, t), _ty(case, d.inner, t))


def _runs(kit, case, only):
    """(check, assignment) pairs the root runs: every check on every assignment, or `only`."""
    if only is not None:
        return [only]
    return [(check, a) for check in case.checks for a in table.check_assignments(kit, check)]


def _fn_insts(builder, case, runs, bad):
    """Every case function once per type a check calls it with, in case order."""
    fns = {fn.name: fn for fn in case.fns}
    wanted = [(name, dict(a).get("t")) for check, a in runs for name in check.ops if name in fns]
    out = []
    seen = set()
    while wanted:
        name, t = wanted.pop(0)
        if (name, t) in seen:
            continue
        seen.add((name, t))
        out.append(_fn_inst(builder, case, fns[name], t, bad))
        wanted.extend((callee, t) for callee in fns[name].calls)
    return out


def _stmts(builder, case, runs, bad):
    fns = {fn.name for fn in case.fns}
    decls = {d.name for d in case.decls}

    def value(body, name, types):
        if name == "b":
            return body.bool_t()
        if name in fns:
            return body.fn(_fn_key(name, types["t"]))
        if name in decls:
            return body.decl(_fn_key(name, types["t"]))
        if name == "k":
            return builder.number(types["k"])
        return body.ty(types[name])

    def stmts(body):
        out = []
        for index, (check, assignment) in enumerate(runs, 1):
            types = dict(assignment)
            ops = [builder.entry(name, value(body, name, types)) for name in check.ops]
            call = builder.call(
                builder.field(body.matrix(), _export(check.name, bad and check.bad)), builder.record(*ops)
            )
            if bad:
                out.append(builder.sequence(call, builder.sequence()))
                continue
            label = " ".join([case.id, check.name] + [str(n) for _, n in assignment])
            out.append(builder.if_only(builder.not_(call), body.fail(index, label)))
        return out

    return stmts


def module(builder, target, case_id, bad=None):
    """The root of a case, or with `bad` = (check name, assignment name) the rejected module of one check."""
    kit = next(k for k in kits.KITS if k.target == target)
    case = spec.case(case_id)
    only = None
    if bad is not None:
        check_name, assignment_name = bad
        check = next(c for c in case.checks if c.name == check_name)
        assignment = next(a for a in table.check_assignments(kit, check) if spec.assignment_name(a) == assignment_name)
        only = (check, assignment)
    runs = _runs(kit, case, only)
    return KITS[target].program(
        builder,
        cases.FILE,
        _decl_insts(builder, case, runs),
        _fn_insts(builder, case, runs, bad is not None),
        _stmts(builder, case, runs, bad is not None),
    )
