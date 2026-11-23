"""jiff-<kit>-test-<area>-<part>.atz: a part of an area's cases (table.py, cases.py) on one kit, checked against the
oracle (checks.py).

- dynamic: the checks run as the module compiles; a failed case panics with its index (`at build` fails).
- llvm: an app whose `main` returns the failed case's index (0 when every case passes), built for Linux and for
  WASI (registry.py: a file per triple, each importing the kit's build for it; the WASI one a command run by
  wasmtime).
- js: a node app (kit_js)."""

import functools
import json

from .. import target_mb as tm
from ..eco_mb import entry
from ..root_mode import APP, platform_let, root_mode_finish
from . import spec, checks, kit, kit_dynamic, kit_js, kit_native, oracle, table
from .cases import CASES

# The size (bytes of a statement's expression JSON) of the cases a staged test function holds (llvm, js): a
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
    out = [
        lambda builder, body, i, c=c, want=want: checks.case_stmt(builder, body, i, c, want)
        for c, want in part_cases(*root)
    ]
    if root == checks.UTF8_ROOT:
        out += [lambda builder, body, i, fx=fx: checks.utf8_stmt(builder, body, i, fx) for fx in checks.UTF8_FIXTURES]
    return out


def _stmts(builder, root, body):
    """The checks of the root `root` ((area, part)), numbered from 1."""
    return [make(builder, body, i) for i, make in enumerate(_makers(root), 1)]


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


def _chunk_fns(builder, x, func, ty, bodies):
    """Appends to `x` a function per staged body of `bodies`, of the type `ty()`, through the target library's
    `func(name)` (`func_declare`/`func_impl`); their binding names, in order."""
    names = []
    for i, code in enumerate(bodies):
        name = "cases_" + str(i)
        declared = builder.record(
            entry("name", builder.string("jiff_" + name)), entry("params", builder.tuple()), entry("ty", ty())
        )
        x.append(builder.let(name, builder.call(func("func_declare"), declared)))
        x.append(
            builder.let(
                name,
                builder.call(
                    func("func_impl"),
                    builder.record(entry("dep", builder.use(name)), entry("body", builder.stage(code))),
                ),
            )
        )
        names.append(name)
    return names


class DynamicBody:
    """The module's top level, where the checks run. A fixture (spec.FIXTURES) is a `list(byte)` bound once at the
    top (`fixtures`: the names used, in order)."""

    def __init__(self, builder):
        self.builder = builder
        self.fixtures = []

    def fixture(self, name):
        if name not in self.fixtures:
            self.fixtures.append(name)
        return self.builder.use("fx_" + name)

    def prim(self, prim):
        if prim == "bool":
            return self.builder.module_builder.types_bool()
        if prim in ("text", "bytes", "text_buf", "bytes_buf"):
            # a list's or option's element (zic_compiler.py, an owned buffer's: spec.BUF_TYPES): the kit's `list(byte)`
            return kit_dynamic.text_t(self.builder)
        return self.builder.module_builder.builtin("types", kit_dynamic.PRIMS[prim])

    def struct(self, name):
        return self.builder.field(self.builder.use("jiff"), name)

    def union(self, name):
        return self.builder.field(self.builder.use("jiff"), name)

    def enum_type(self, name):
        return self.builder.field(self.builder.use("jiff"), name, "type")

    def option(self, ty):
        return self.builder.call(self.builder.module_builder.types_option(), kit.ty_of(self, ty))

    def list_type(self, ty):
        return self.builder.list_type(kit.ty_of(self, ty))

    def fn(self, name):
        return self.builder.field(self.builder.use("jiff"), name)

    def fail(self, index):
        return self.builder.module_builder.panic(self.builder.string("jiff: case " + str(index) + " failed"))

    def string(self, value):
        return self.builder.string(value)

    def text(self, value):
        return self.builder.call(self.fn("text_from_string"), self.string(value))

    def text_out(self, x):
        return self.builder.call(self.fn("text_to_string"), x)

    def borrow(self, ty, x):
        """The owned `x` itself (checks.py): memory is managed."""
        return x

    def sink(self):
        return None

    def tzdb(self):
        """The bundled time zone database (tzdb.py): the kit's function making it."""
        return self.builder.call(self.fn("tzdb_bundled"), self.builder.tuple())


def _dynamic_fixture(builder, name):
    """The statements binding the fixture `name` as `fx_<name>`, a `list(byte)` decoded from its lowercase hex
    digits (a fixture's bytes need not be UTF-8, so no string holds them)."""
    mb = builder.module_builder
    fx, hi = "fx_" + name, "fx_" + name + "_hi"
    digit = builder.call_method(builder.use("ch"), "wrap", mb.types_int())
    value = builder.if_else(
        mb.operator_lt(digit, builder.int_of(58)),
        mb.operator_sub(builder.call_method(builder.use("ch"), "wrap", mb.types_int()), builder.int_of(48)),
        mb.operator_sub(builder.call_method(builder.use("ch"), "wrap", mb.types_int()), builder.int_of(87)),
    )
    pair = mb.operator_add(mb.operator_mul(builder.use(hi), builder.int_of(16)), builder.use("d"))
    step = builder.sequence(
        builder.let("d", value),
        builder.if_else(
            mb.operator_lt(builder.use(hi), builder.int_of(0)),
            mb.set(builder.use(hi), builder.use("d")),
            builder.sequence(
                builder.push(builder.use(fx), builder.call_method(pair, "wrap", mb.types_byte())),
                mb.set(builder.use(hi), builder.int_of(-1)),
            ),
        ),
    )
    return [
        builder.let(fx, builder.list_new(mb.types_byte())),
        builder.let(hi, builder.int_of(-1)),
        builder.foreach(builder.call(mb.eval_str_utf8(), builder.string(spec.FIXTURES[name].hex())), "ch", step),
    ]


def dynamic(builder, area):
    body = DynamicBody(builder)
    stmts = _stmts(builder, area, body)
    fixtures = [s for name in body.fixtures for s in _dynamic_fixture(builder, name)]
    return [builder.let("jiff", builder.import_local("jiff", kit_dynamic.FILE)), *fixtures, *stmts]


class NativeBody:
    """The entry function's view: module bindings one stage up. A text constant is a `cstr_dep` bound at the module
    level (`texts`: {text: binding name}); a printer appends to the chunk function's buffer `out`."""

    def __init__(self, builder):
        self.builder = builder
        self.texts = {}
        self.fixtures = []

    def fixture(self, name):
        """The fixture `name` (spec.FIXTURES) as a `str` over its `data_dep` (`fx_<name>`, bound at the module
        level)."""
        if name not in self.fixtures:
            self.fixtures.append(name)
        builder = self.builder
        n = builder.module_builder.as_(
            builder.number(len(spec.FIXTURES[name])), builder.lower(builder.field(builder.use("lib"), "usize"))
        )
        return builder.module_builder.as_(
            builder.tuple(builder.call(builder.lower(builder.use("fx_" + name)), builder.tuple()), n),
            self._jl("str_of"),
        )

    def string(self, value):
        if value not in self.texts:
            self.texts[value] = "text_" + str(len(self.texts))
        return self.builder.module_builder.as_(
            self.builder.call(self.builder.lower(self.builder.use(self.texts[value])), self.builder.tuple()),
            self._jl("str_of"),
        )

    def text(self, value):
        return self.string(value)

    def text_out(self, x):
        return self.builder.call(self.fn("text_to_string"), x)

    def borrow(self, ty, x):
        """A borrow of the owned `x` of the type reference `ty` (checks.py): the kit's borrow type of it."""
        builder = self.builder
        return builder.module_builder.as_(
            x, builder.lower(builder.field(builder.field(builder.use("jiff"), "setup"), kit_native.ref_name(ty)))
        )

    def sink(self):
        return self.builder.module_builder.as_(self.builder.use("out"), self._jl("bytes_mut"))

    def tzdb(self):
        """The bundled time zone database (tzdb.py): the kit's function making it."""
        return self.builder.call(self.fn("tzdb_bundled"), self.builder.tuple())

    def _jl(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("jiff"), name))

    def prim(self, prim):
        return self.builder.lower(self.builder.field(self.builder.use("lib"), kit_native.PRIMS[prim]))

    def struct(self, name):
        return self._jl(name)

    def union(self, name):
        return self._jl(name)

    def option(self, ty):
        return self._jl("o_" + ty)

    def fn(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("jiff"), name))

    def fail(self, index):
        builder = self.builder
        return builder.module_builder.return_to(
            "main",
            builder.module_builder.as_(builder.number(index), builder.lower(builder.field(builder.use("lib"), "i32"))),
        )


def native(builder, area):
    lib = kit_native.LIB
    setup = [
        builder.let("lib", builder.import_local("lib", lib)),
        builder.let("m", builder.call(builder.field(builder.use("lib"), "new"), builder.tuple())),
    ]
    setup.append(
        builder.let(
            "entry_t",
            builder.call(
                builder.field(builder.use("lib"), "fn"),
                builder.record(
                    entry("params", builder.tuple()), entry("ret", builder.field(builder.use("lib"), "i32"))
                ),
            ),
        )
    )
    setup.append(
        builder.return_(
            builder.record(
                entry("lib", builder.use("lib")), entry("m", builder.use("m")), entry("entry_t", builder.use("entry_t"))
            )
        )
    )
    # the target is the setup level's (one instance: the module `m` is made by it)
    x = [
        builder.let("k", builder.lower(builder.module_builder.sequence(setup))),
        builder.let("lib", builder.field(builder.use("k"), "lib")),
    ]
    x.append(builder.let("jiff", builder.import_local("jiff", kit_native.FILE)))
    x.append(builder.let("m", builder.field(builder.use("k"), "m")))
    body = NativeBody(builder)

    def i32(value):
        return builder.module_builder.as_(value, builder.lower(builder.field(builder.use("lib"), "i32")))

    def main_block(stmts):
        """llvm: a `return` leaves its innermost block: the failures leave the block labeled `main` with their
        index, else it yields 0."""
        return builder.return_(
            builder.module_builder.labeled(
                "main", builder.sequence(*stmts, builder.module_builder.return_to("main", i32(builder.number(0))))
            )
        )

    chunks = _chunks(_stmts(builder, area, body))
    for value, name in body.texts.items():
        dep = builder.record(entry("name", builder.string("jiff_" + name)), entry("text", builder.string(value)))
        x.append(builder.let(name, builder.call(builder.field(builder.use("lib"), "cstr_dep"), dep)))
    for name in body.fixtures:
        values = builder.tuple(*[builder.number(b) for b in spec.FIXTURES[name]])
        dep = builder.record(
            entry("name", builder.string("jiff_fx_" + name)),
            entry("elem", builder.field(builder.use("lib"), "u8")),
            entry("values", values),
        )
        x.append(builder.let("fx_" + name, builder.call(builder.field(builder.use("lib"), "data_dep"), dep)))
    if any(spec.is_printer(spec.fn_named(c.fn)) for c, _ in part_cases(*area)):
        # the buffer the printers append to, owned by each chunk function
        def out():
            return builder.let("out", builder.call(body._jl("bytes_new"), builder.tuple()))

        chunks = [[out(), *c] for c in chunks]
    bodies = [builder.sequence(main_block(c)) for c in chunks]
    names = _chunk_fns(
        builder,
        x,
        lambda f: builder.field(builder.use("lib"), f),
        lambda: builder.field(builder.use("k"), "entry_t"),
        bodies,
    )
    stmts = []
    for n in names:
        stmts.append(builder.let("r_" + n, builder.call(builder.lower(builder.use(n)), builder.tuple())))
        stmts.append(
            builder.if_only(
                builder.module_builder.operator_ne(builder.use("r_" + n), i32(builder.number(0))),
                builder.module_builder.return_to("main", builder.use("r_" + n)),
            )
        )
    stmts = [main_block(stmts)]
    x.append(platform_let(builder))
    x.append(
        builder.call(
            builder.field(builder.use("platform"), "main_fn"),
            builder.record(
                entry("mod", builder.use("m")),
                entry("params", builder.tuple()),
                entry("ty", builder.field(builder.use("k"), "entry_t")),
                entry("body", builder.stage(builder.sequence(*stmts))),
            ),
        )
    )
    x.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("m")))
    return x


class JsBody:
    """The script's view: module bindings one stage up."""

    def __init__(self, builder):
        self.builder = builder
        self.fixtures = []

    def fixture(self, name):
        """The fixture `name` (spec.FIXTURES): the chunk function's binding `fx_<name>` (`_js_fixture`)."""
        if name not in self.fixtures:
            self.fixtures.append(name)
        return self.builder.use("fx_" + name)

    def _jl(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("jiff"), name))

    def prim(self, prim):
        return self.builder.lower(self.builder.field(self.builder.use("js"), kit_js.prim_name(prim)))

    def struct(self, name):
        return self._jl(name)

    def union(self, name):
        return self._jl(name)

    def option(self, ty):
        return self._jl("o_" + ty)

    def fn(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("jiff"), name))

    def fail(self, index):
        builder = self.builder
        return builder.call(
            builder.lower(builder.use("exit")),
            builder.module_builder.as_(
                builder.number(index), builder.lower(builder.field(builder.use("js"), "number"))
            ),
        )

    def string(self, value):
        return self.builder.module_builder.as_(
            self.builder.string(value), self.builder.lower(self.builder.field(self.builder.use("js"), "string"))
        )

    def text(self, value):
        return self.builder.call(self.fn("text_from_string"), self.string(value))

    def text_out(self, x):
        return self.builder.call(self.fn("text_to_string"), x)

    def borrow(self, ty, x):
        """The owned `x` itself (checks.py): memory is managed."""
        return x

    def sink(self):
        return None

    def tzdb(self):
        """The bundled time zone database (tzdb.py): the kit's function making it."""
        return self.builder.call(self.fn("tzdb_bundled"), self.builder.tuple())


def js(builder, area):
    x = [
        builder.let("js", builder.import_local("js", "js-es2020.atz")),
        builder.let("jiff", builder.import_local("jiff", kit_js.FILE)),
    ]
    x.append(builder.let("m", builder.call(builder.field(builder.use("js"), "new"), builder.tuple())))
    exit_t = builder.call(
        builder.field(builder.use("js"), "fn"),
        builder.record(
            entry("params", builder.tuple(builder.field(builder.use("js"), "number"))),
            entry("ret", builder.field(builder.use("js"), "void")),
        ),
    )
    x.append(
        builder.let(
            "exit",
            builder.call(
                builder.field(builder.use("js"), "global_fn"),
                builder.record(entry("name", builder.string("process.exit")), entry("ty", exit_t)),
            ),
        )
    )
    chunk_t = builder.call(
        builder.field(builder.use("js"), "fn"),
        builder.record(entry("params", builder.tuple()), entry("ret", builder.field(builder.use("js"), "void"))),
    )
    x.append(builder.let("chunk_t", chunk_t))
    body = JsBody(builder)
    # each case's statement with the fixtures it uses: a chunk function binds those of its cases
    stmts = []
    for i, make in enumerate(_makers(area), 1):
        stmts.append((make(builder, body, i), list(body.fixtures)))
        body.fixtures.clear()
    if any(names for _, names in stmts):
        # Node's `Buffer.from(hex, "hex")`: a fixture's bytes (spec.FIXTURES; a `Buffer` is a `Uint8Array`)
        from_t = builder.call(
            builder.field(builder.use("js"), "fn"),
            builder.record(
                entry(
                    "params",
                    builder.tuple(
                        builder.field(builder.use("js"), "string"), builder.field(builder.use("js"), "string")
                    ),
                ),
                entry("ret", builder.field(builder.field(builder.use("js"), "uint8array"), "type")),
            ),
        )
        buffer_from = builder.call(
            builder.field(builder.use("js"), "global_fn"),
            builder.record(entry("name", builder.string("Buffer.from")), entry("ty", from_t)),
        )
        x.append(builder.let("buffer_from", buffer_from))

    def fixture(name):
        hex_ = body.string(spec.FIXTURES[name].hex())
        return builder.let(
            "fx_" + name,
            builder.call(builder.lower(builder.use("buffer_from")), builder.tuple(hex_, body.string("hex"))),
        )

    bodies = []
    for chunk in _chunks([s for s, _ in stmts]):
        used = []
        for s, names in stmts:
            if any(s is c for c in chunk):
                used += [n for n in names if n not in used]
        bodies.append(builder.sequence(*[fixture(n) for n in used], *chunk))
    names = _chunk_fns(
        builder, x, lambda f: builder.field(builder.use("js"), f), lambda: builder.use("chunk_t"), bodies
    )
    x.append(
        tm.module_must(
            builder,
            builder.call_method(
                builder.use("m"),
                "run",
                builder.stage(
                    builder.sequence(*[builder.call(builder.lower(builder.use(n)), builder.tuple()) for n in names])
                ),
            ),
        )
    )
    x.append(
        builder.let(
            "out",
            tm.module_must(
                builder,
                builder.call_method(
                    builder.use("m"), "render", builder.record(entry("frames", builder.string("frames.json")))
                ),
            ),
        )
    )
    x.append(
        builder.return_(
            builder.call(
                builder.module_builder.builtin("app"),
                builder.record(
                    entry(
                        "executor", builder.option_some(builder.module_builder.types_string(), builder.string("node"))
                    ),
                    entry(
                        "bytes",
                        builder.call(builder.module_builder.eval_str_utf8(), builder.field(builder.use("out"), "js")),
                    ),
                ),
            )
        )
    )
    return x


def module(builder, kit, area, part):
    root = (area, part)
    if kit == "dynamic":
        return dynamic(builder, root)
    if kit == "js":
        return js(builder, root)
    return native(builder, root)
