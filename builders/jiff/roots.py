"""jiff-<target>-test-<area>-<part>.atz: a part of an area's cases (table.py, cases.py) on one target, checked
against the oracle (checks.py).

- dynamic: the checks run as the module compiles; a failed case panics with its index (`at build` fails).
- wat: a wasi app whose `_start` runs the checks, exiting with the failed case's index through `proc_exit`.
- llvm: a native app whose `main` returns the failed case's index (0 when every case passes).
- js: a node app (kit_js)."""

import functools
import json

from .. import target_mb as tm
from ..eco_mb import p
from ..root_mode import APP, root_mode_finish
from . import spec, checks, kit, kit_dynamic, kit_js, kit_native, oracle, table
from .cases import CASES

# The size (bytes of a statement's expression JSON) of the cases a staged test function holds (wat, llvm, js): a
# function's staged body is one item of the root's JVM method, which the compiler can't split across its method
# chunks (32000 bytes of bytecode), so the cases are spread over functions (`jiff_cases_<i>`) the entry calls in
# order, by size (case sizes differ by orders of magnitude: a span case against an int case).
CHUNK_SIZE = 150000


@functools.cache
def _area_cases():
    """{area: [(case, expected)]}: every case with its expected result (the oracle's, read once), by its
    function's area, in case order."""
    expected = oracle.load()
    assert len(expected) == len(CASES), (len(expected), len(CASES))
    out = {}
    for c, want in zip(CASES, expected):
        out.setdefault(spec.area_of(spec.fn_named(c.fn)), []).append((c, want))
    return out


def part_cases(area, part):
    """(case, expected) of the part `part` of the area `area`'s cases (table.PARTS: the area's cases in order, split
    into that many runs of nearly equal length)."""
    pairs = _area_cases()[area]
    parts = table.PARTS[area]
    size = -(-len(pairs) // parts)
    return pairs[part * size : (part + 1) * size]


def _makers(root):
    """The makers `make(e, body, index)` of the root `root`'s checks ((area, part)): its cases, then (on
    checks.UTF8_ROOT) the kits' `text_to_string` checks."""
    out = [lambda e, body, i, c=c, want=want: checks.case_stmt(e, body, i, c, want) for c, want in part_cases(*root)]
    if root == checks.UTF8_ROOT:
        out += [lambda e, body, i, fx=fx: checks.utf8_stmt(e, body, i, fx) for fx in checks.UTF8_FIXTURES]
    return out


def _stmts(e, root, body):
    """The checks of the root `root` ((area, part)), numbered from 1."""
    return [make(e, body, i) for i, make in enumerate(_makers(root), 1)]


def _chunks(stmts):
    """The case statements in consecutive runs of at most `CHUNK_SIZE` (a statement larger alone is a run alone)."""
    out, size = [], 0
    for stmt in stmts:
        n = len(json.dumps(stmt))
        if not out or size + n > CHUNK_SIZE:
            out.append([])
            size = 0
        out[-1].append(stmt)
        size += n
    return out


def _chunk_fns(e, x, func, ty, bodies):
    """Appends to `x` a function per staged body of `bodies`, of the type `ty()`, through the target library's
    `func(name)` (`func_declare`/`func_impl`); their binding names, in order."""
    names = []
    for i, code in enumerate(bodies):
        name = "cases_" + str(i)
        declared = e.rec(p("name", e.s("jiff_" + name)), p("params", e.tup()), p("ty", ty()))
        x.append(e.let(name, e.call(func("func_declare"), declared)))
        x.append(e.let(name, e.call(func("func_impl"), e.rec(p("dep", e.v(name)), p("body", e.stage(code))))))
        names.append(name)
    return names


class DynamicBody:
    """The module's top level, where the checks run. A fixture (spec.FIXTURES) is a `list(byte)` bound once at the
    top (`fixtures`: the names used, in order)."""

    def __init__(self, e):
        self.e = e
        self.fixtures = []

    def fixture(self, name):
        if name not in self.fixtures:
            self.fixtures.append(name)
        return self.e.v("fx_" + name)

    def prim(self, prim):
        if prim == "bool":
            return self.e.mb.types_bool()
        if prim in ("text", "bytes"):
            # a list's or option's element (zic_compiler.py): the kit's `list(byte)`
            return kit_dynamic.text_t(self.e)
        return self.e.mb.builtin("types", kit_dynamic.PRIMS[prim])

    def struct(self, name):
        return self.e.fld(self.e.v("jiff"), name)

    def union(self, name):
        return self.e.fld(self.e.v("jiff"), name)

    def enum_type(self, name):
        return self.e.fld(self.e.v("jiff"), name, "type")

    def option(self, ty):
        return self.e.call(self.e.mb.types_option(), kit.ty_of(self, ty))

    def list_type(self, ty):
        return self.e.list_type(kit.ty_of(self, ty))

    def fn(self, name):
        return self.e.fld(self.e.v("jiff"), name)

    def fail(self, index):
        return self.e.mb.panic(self.e.s("jiff: case " + str(index) + " failed"))

    def string(self, value):
        return self.e.s(value)

    def text(self, value):
        return self.e.call(self.fn("text_from_string"), self.string(value))

    def text_out(self, x):
        return self.e.call(self.fn("text_to_string"), x)

    def sink(self):
        return None

    def tzdb(self):
        """The bundled time zone database (tzdb.py): the kit's function making it."""
        return self.e.call(self.fn("tzdb_bundled"), self.e.tup())


def _dynamic_fixture(e, name):
    """The statements binding the fixture `name` as `fx_<name>`, a `list(byte)` decoded from its lowercase hex
    digits (a fixture's bytes need not be UTF-8, so no string holds them)."""
    mb = e.mb
    fx, hi = "fx_" + name, "fx_" + name + "_hi"
    digit = e.call_m(e.v("ch"), "wrap", mb.types_int())
    value = e.if_else(
        mb.operator_lt(digit, e.int_of(58)),
        mb.operator_sub(e.call_m(e.v("ch"), "wrap", mb.types_int()), e.int_of(48)),
        mb.operator_sub(e.call_m(e.v("ch"), "wrap", mb.types_int()), e.int_of(87)),
    )
    pair = mb.operator_add(mb.operator_mul(e.v(hi), e.int_of(16)), e.v("d"))
    step = e.seq(
        e.let("d", value),
        e.if_else(
            mb.operator_lt(e.v(hi), e.int_of(0)),
            mb.set(e.v(hi), e.v("d")),
            e.seq(e.push(e.v(fx), e.call_m(pair, "wrap", mb.types_byte())), mb.set(e.v(hi), e.int_of(-1))),
        ),
    )
    return [
        e.let(fx, e.list_new(mb.types_byte())),
        e.let(hi, e.int_of(-1)),
        e.foreach(e.call(mb.eval_str_utf8(), e.s(spec.FIXTURES[name].hex())), "ch", step),
    ]


def dynamic(e, area):
    body = DynamicBody(e)
    stmts = _stmts(e, area, body)
    fixtures = [s for name in body.fixtures for s in _dynamic_fixture(e, name)]
    return [e.let("jiff", e.import_local("jiff", kit_dynamic.FILE)), *fixtures, *stmts]


class NativeBody:
    """The entry function's view: module bindings one stage up. A text constant is a `cstr_dep` bound at the module
    level (`texts`: {text: binding name}); a printer appends to the chunk function's buffer `out`."""

    def __init__(self, e, kind):
        self.e = e
        self.kind = kind
        self.texts = {}
        self.fixtures = []

    def fixture(self, name):
        """The fixture `name` (spec.FIXTURES) as a `str` over its `data_dep` (`fx_<name>`, bound at the module
        level)."""
        if name not in self.fixtures:
            self.fixtures.append(name)
        e = self.e
        n = e.mb.as_(e.n(len(spec.FIXTURES[name])), self.prim("i32"))
        return e.mb.as_(e.tup(e.call(e.lower(e.v("fx_" + name)), e.tup()), n), self._jl("str_of"))

    def string(self, value):
        if value not in self.texts:
            self.texts[value] = "text_" + str(len(self.texts))
        return self.e.mb.as_(self.e.call(self.e.lower(self.e.v(self.texts[value])), self.e.tup()), self._jl("str_of"))

    def text(self, value):
        return self.string(value)

    def text_out(self, x):
        return self.e.call(self.fn("text_to_string"), x)

    def sink(self):
        return self.e.mb.as_(self.e.v("out"), self._jl("bytes_mut"))

    def tzdb(self):
        """The bundled time zone database (tzdb.py): the kit's function making it."""
        return self.e.call(self.fn("tzdb_bundled"), self.e.tup())

    def _jl(self, name):
        return self.e.lower(self.e.fld(self.e.v("jiff"), name))

    def prim(self, prim):
        return self.e.lower(self.e.fld(self.e.v("lib"), kit_native.PRIMS[prim]))

    def struct(self, name):
        return self._jl(name)

    def union(self, name):
        return self._jl(name)

    def option(self, ty):
        return self._jl("o_" + ty)

    def fn(self, name):
        return self.e.lower(self.e.fld(self.e.v("jiff"), name))

    def fail(self, index):
        e = self.e
        if self.kind == "wasm":
            return e.call(e.lower(e.v("proc_exit")), e.mb.as_(e.n(index), e.lower(e.fld(e.v("lib"), "u32"))))
        return e.mb.return_to("main", e.mb.as_(e.n(index), e.lower(e.fld(e.v("lib"), "i32"))))


def native(e, kind, area):
    lib = kit_native.LIBS[kind]
    entry_ret = "void" if kind == "wasm" else "i32"
    setup = [e.let("lib", e.import_local("lib", lib)), e.let("m", e.call(e.fld(e.v("lib"), "new"), e.tup()))]
    setup.append(
        e.let(
            "entry_t",
            e.call(e.fld(e.v("lib"), "fn"), e.rec(p("params", e.tup()), p("ret", e.fld(e.v("lib"), entry_ret)))),
        )
    )
    setup.append(e.ret(e.rec(p("m", e.v("m")), p("entry_t", e.v("entry_t")))))
    x = [e.let("lib", e.import_local("lib", lib)), e.let("jiff", e.import_local("jiff", kit_native.FILES[kind]))]
    if kind == "wasm":
        x.append(e.let("wasi", e.import_local("wasi", "wasi-0.1.atz")))
        x.append(
            e.let(
                "proc_exit",
                e.call(
                    e.fld(e.v("lib"), "import_fn"),
                    e.rec(
                        p("module", e.fld(e.v("wasi"), "module")),
                        p("name", e.s("proc_exit")),
                        p("ty", e.fld(e.v("wasi"), "proc_exit_t")),
                    ),
                ),
            )
        )
    x.append(e.let("k", e.lower(e.mb.seq(setup))))
    x.append(e.let("m", e.fld(e.v("k"), "m")))
    body = NativeBody(e, kind)

    def i32(value):
        return e.mb.as_(value, e.lower(e.fld(e.v("lib"), "i32")))

    def main_block(stmts):
        """llvm: a `return` leaves its innermost block: the failures leave the block labeled `main` with their
        index, else it yields 0."""
        return e.ret(e.mb.labeled("main", e.seq(*stmts, e.mb.return_to("main", i32(e.n(0))))))

    chunks = _chunks(_stmts(e, area, body))
    for value, name in body.texts.items():
        dep = e.rec(p("name", e.s("jiff_" + name)), p("text", e.s(value)))
        x.append(e.let(name, e.call(e.fld(e.v("lib"), "cstr_dep"), dep)))
    for name in body.fixtures:
        values = e.tup(*[e.n(b) for b in spec.FIXTURES[name]])
        dep = e.rec(p("name", e.s("jiff_fx_" + name)), p("elem", e.fld(e.v("lib"), "u8")), p("values", values))
        x.append(e.let("fx_" + name, e.call(e.fld(e.v("lib"), "data_dep"), dep)))
    if any(spec.is_printer(spec.fn_named(c.fn)) for c, _ in part_cases(*area)):
        # the buffer the printers append to, owned by each chunk function
        def out():
            return e.let("out", e.mb.as_(e.call(body._jl("bytes_new"), e.tup()), body._jl("bytes_own")))

        chunks = [[out(), *c] for c in chunks]
    bodies = [e.seq(main_block(c)) if kind == "llvm" else e.seq(*c) for c in chunks]
    names = _chunk_fns(e, x, lambda f: e.fld(e.v("lib"), f), lambda: e.fld(e.v("k"), "entry_t"), bodies)
    if kind == "llvm":
        stmts = []
        for n in names:
            stmts.append(e.let("r_" + n, e.call(e.lower(e.v(n)), e.tup())))
            stmts.append(e.if_only(e.mb.operator_ne(e.v("r_" + n), i32(e.n(0))), e.mb.return_to("main", e.v("r_" + n))))
        stmts = [main_block(stmts)]
    else:
        stmts = [e.call(e.lower(e.v(n)), e.tup()) for n in names]
    x.append(
        e.call(
            e.fld(e.v("lib"), "export_fn"),
            e.rec(
                p("mod", e.v("m")),
                p("name", e.s("_start" if kind == "wasm" else "main")),
                p("params", e.tup()),
                p("ty", e.fld(e.v("k"), "entry_t")),
                p("body", e.stage(e.seq(*stmts))),
            ),
        )
    )
    if kind == "wasm":
        x.append(e.ret(e.call(e.fld(e.v("lib"), "build"), tm.module_must(e, e.call_m0(e.v("m"), "render")))))
    else:
        x.append(root_mode_finish(APP, e, e.v("lib"), e.v("m")))
    return x


class JsBody:
    """The script's view: module bindings one stage up."""

    def __init__(self, e):
        self.e = e
        self.fixtures = []

    def fixture(self, name):
        """The fixture `name` (spec.FIXTURES): the chunk function's binding `fx_<name>` (`_js_fixture`)."""
        if name not in self.fixtures:
            self.fixtures.append(name)
        return self.e.v("fx_" + name)

    def _jl(self, name):
        return self.e.lower(self.e.fld(self.e.v("jiff"), name))

    def prim(self, prim):
        return self.e.lower(self.e.fld(self.e.v("js"), kit_js.prim_name(prim)))

    def struct(self, name):
        return self._jl(name)

    def union(self, name):
        return self._jl(name)

    def option(self, ty):
        return self._jl("o_" + ty)

    def fn(self, name):
        return self.e.lower(self.e.fld(self.e.v("jiff"), name))

    def fail(self, index):
        e = self.e
        return e.call(e.lower(e.v("exit")), e.mb.as_(e.n(index), e.lower(e.fld(e.v("js"), "number"))))

    def string(self, value):
        return self.e.mb.as_(self.e.s(value), self.e.lower(self.e.fld(self.e.v("js"), "string")))

    def text(self, value):
        return self.e.call(self.fn("text_from_string"), self.string(value))

    def text_out(self, x):
        return self.e.call(self.fn("text_to_string"), x)

    def sink(self):
        return None

    def tzdb(self):
        """The bundled time zone database (tzdb.py): the kit's function making it."""
        return self.e.call(self.fn("tzdb_bundled"), self.e.tup())


def js(e, area):
    x = [e.let("js", e.import_local("js", "js-es2020.atz")), e.let("jiff", e.import_local("jiff", kit_js.FILE))]
    x.append(e.let("m", e.call(e.fld(e.v("js"), "new"), e.tup())))
    exit_t = e.call(
        e.fld(e.v("js"), "fn"),
        e.rec(p("params", e.tup(e.fld(e.v("js"), "number"))), p("ret", e.fld(e.v("js"), "void"))),
    )
    x.append(
        e.let("exit", e.call(e.fld(e.v("js"), "global_fn"), e.rec(p("name", e.s("process.exit")), p("ty", exit_t))))
    )
    chunk_t = e.call(e.fld(e.v("js"), "fn"), e.rec(p("params", e.tup()), p("ret", e.fld(e.v("js"), "void"))))
    x.append(e.let("chunk_t", chunk_t))
    body = JsBody(e)
    # each case's statement with the fixtures it uses: a chunk function binds those of its cases
    stmts = []
    for i, make in enumerate(_makers(area), 1):
        stmts.append((make(e, body, i), list(body.fixtures)))
        body.fixtures.clear()
    if any(names for _, names in stmts):
        # Node's `Buffer.from(hex, "hex")`: a fixture's bytes (spec.FIXTURES; a `Buffer` is a `Uint8Array`)
        from_t = e.call(
            e.fld(e.v("js"), "fn"),
            e.rec(
                p("params", e.tup(e.fld(e.v("js"), "string"), e.fld(e.v("js"), "string"))),
                p("ret", e.fld(e.fld(e.v("js"), "uint8array"), "type")),
            ),
        )
        buffer_from = e.call(e.fld(e.v("js"), "global_fn"), e.rec(p("name", e.s("Buffer.from")), p("ty", from_t)))
        x.append(e.let("buffer_from", buffer_from))

    def fixture(name):
        hex_ = body.string(spec.FIXTURES[name].hex())
        return e.let("fx_" + name, e.call(e.lower(e.v("buffer_from")), e.tup(hex_, body.string("hex"))))

    bodies = []
    for chunk in _chunks([s for s, _ in stmts]):
        used = []
        for s, names in stmts:
            if any(s is c for c in chunk):
                used += [n for n in names if n not in used]
        bodies.append(e.seq(*[fixture(n) for n in used], *chunk))
    names = _chunk_fns(e, x, lambda f: e.fld(e.v("js"), f), lambda: e.v("chunk_t"), bodies)
    x.append(
        tm.module_must(e, e.call_m(e.v("m"), "run", e.stage(e.seq(*[e.call(e.lower(e.v(n)), e.tup()) for n in names]))))
    )
    x.append(e.let("out", tm.module_must(e, e.call_m(e.v("m"), "render", e.rec(p("frames", e.s("frames.json")))))))
    x.append(
        e.ret(
            e.call(
                e.mb.builtin("app"),
                e.rec(
                    p("executor", e.opt_some(e.mb.types_string(), e.s("node"))),
                    p("bytes", e.call(e.mb.eval_str_utf8(), e.fld(e.v("out"), "js"))),
                ),
            )
        )
    )
    return x


def module(e, target, area, part):
    root = (area, part)
    if target == "dynamic":
        return dynamic(e, root)
    if target == "js":
        return js(e, root)
    return native(e, target, root)
