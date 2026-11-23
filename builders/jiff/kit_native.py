"""jiff-llvm.atz: the jiff port on the llvm target (a file per architecture, jiff-llvm-x86_64.atz and
jiff-llvm-wasm32.atz, registry.py), but for the now area, whose platform functions are the platform's: its functions are
jiff-now-<platform>.atz's (now_native.py), built on this module's `setup` (its types), `fns` (the functions the now area
calls) and `texts` (the text constants it uses). Data is by value: a struct is the
target's named record (`lib.record_declare`, given its fields by `lib.record_impl`; a record literal cast to it
constructs one), a union a union-llvm.atz union.

Exports, by the spec's names (spec.py):
- every function, a function dependency (declared, then implemented, so bodies call each
  other in any order): a module gets it when its code first calls it; it takes its parameters as a tuple (one as
  itself); a fallible one returns its result union;
- every struct's type (`date`, ...);
- every enum (`weekday`, ...): `{type, <variant>...}`, a union of payload-less variants (a constructor takes `()`);
- `e`, the error union, and `r_<ty>`, the result unions: `{type, <variant>...}`, the type and a constructor per
  variant;
- `fn_t_<name>`, every function's type;
- `text_to_string` (and its type `fn_t_text_to_string`): a text as a string (a `str` too) in the result union
  `r_text`, after checking its bytes are UTF-8 (the core's `tzif_utf8_valid`), else the error `text_invalid_utf8`;
- `str_t`, `str_of` (slice-llvm.atz's `slice(u8)`: the text), `bytes_t`, `bytes_mut`, `bytes_new`
  (vec-llvm.atz's `vec(u8)`: the buffer a printer appends to, borrowed mutably), `t_u8`.

The abstract prims are the target's `i8 i16 i32 i64`, `f64` and `i1` (bool); an i128 is llvm's own `i128`. The core's
text and byte positions and lengths are i64 (every kit's); a view's or buffer's are the triple's `usize`, which the
kit functions convert to and from (wrapping, the core's positions being within the view).

Text (spec.KIT_TYPES): a `text` is a `str`, read directly (binary data, `bytes`, is a `str` too, taken as itself
by the exported functions), and a `sink` is a `bytes_mut`, the caller's buffer
(text-llvm.atz's convention). A printer's exported form takes the buffer and returns the `str` view of what it
appended (it points into the buffer: read it before the buffer grows again; a printer writes UTF-8 only); the kit's
sink functions are not exported. A text is UTF-8 only once `text_to_string` says so."""

from .. import target_mb as tm
from ..eco_mb import entry
from . import core, kit, spec, table, tzdb_module

# the kit's name (spec.KITS)
KIT = "llvm"
# the area whose functions are the platform's module's (now_native.py)
NOW = "now"
FILE = "jiff-llvm.atz"
LIB = "llvm-ir-22.atz"
UNION = "union-llvm.atz"
OPTION = "option-llvm.atz"
SLICE = "slice-llvm.atz"
VEC = "vec-llvm.atz"
SHARED = "shared-llvm.atz"
LIFETIMES = "lifetimes.atz"

# The text bindings (made in the setup block, exported): the `str` type and its constructing type, the byte buffer's
# types and constructor, the byte.
TEXT_BINDINGS = ["t_text", "str_of", "bytes_t", "t_sink", "bytes_new", "t_u8"]
# The owned buffers (spec.BUF_TYPES): byte vecs, `bytes_t`.
BUF_BINDINGS = ["t_text_buf", "t_bytes_buf"]
# The bundled time zone database's bindings (tzdb.py, made in the setup block, exported): its record type (spec
# KIT_TYPES `tzdb`), the index's constructing type.
TZDB_BINDINGS = ["t_tzdb", "tzdb_index_of"]
# their export names
TEXT_EXPORTS = {"t_text": "str_t", "t_sink": "bytes_mut"}

PRIMS = {"i8": "i8", "i16": "i16", "i32": "i32", "i64": "i64", "f64": "f64", "bool": "i1"}

# The i128 representation (spec.REPRS): llvm's own `i128`.
REPR = "native"
# The target prims the kit binds (`t_<prim>`): the abstract prims', llvm's `i128` and the triple's `usize` (the type
# of a slice's or vec's length and index: a kit function converts the core's i64 positions to it).
BOUND_PRIMS = sorted(set(PRIMS.values()) | {"i128", "usize"})


class Body:
    """Op values in a function body: the module's bindings one stage up."""

    def __init__(self, builder):
        self.builder = builder

    def _lo(self, name):
        return self.builder.lower(self.builder.use(name))

    def prim(self, prim):
        if prim == "i128":
            return self._lo("t_i128")
        if spec.is_kit_type(prim):
            return self._lo("t_" + prim)
        return self._lo("t_" + PRIMS[prim])

    def usize(self):
        return self._lo("t_usize")

    def struct(self, name):
        return self._lo("s_" + name)

    def ref_type(self, ty):
        return self._lo(ref_name(ty))

    def shared_type(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("sh_" + name), "type"))

    def union(self, name):
        return self._lo("u_" + name)

    def enum_type(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("u_n_" + name), "type"))

    def option(self, ty):
        return self._lo("o_" + ty)

    def option_type(self, ty):
        return self.builder.lower(self.builder.field(self.builder.use("o_" + ty), "type"))

    def fn(self, name):
        return self._lo("fn_" + name)

    def param(self, name):
        return self.builder.use(name)

    def text_const(self, value):
        """A `str` over the constant's `cstr_dep` (bound at the module level, before the functions)."""
        return self.builder.module_builder.as_(
            self.builder.call(self._lo(core.text_op(value)), self.builder.tuple()), self._lo("str_of")
        )

    def core(self, area):
        return self._lo("jiff_" + area)


class SetupBody:
    """The setup block's own bindings, where the types are made."""

    def __init__(self, builder):
        self.builder = builder

    def prim(self, prim):
        if prim == "i128":
            return self.builder.use("t_i128")
        if spec.is_kit_type(prim):
            return self.builder.use("t_" + prim)
        return self.builder.use("t_" + PRIMS[prim])

    def struct(self, name):
        return self.builder.use("s_" + name)

    def ref_type(self, ty):
        return self.builder.use(ref_name(ty))

    def shared_type(self, name):
        return self.builder.field(self.builder.use("sh_" + name), "type")

    def enum_type(self, name):
        return self.builder.use("ut_n_" + name)

    def option_type(self, ty):
        return self.builder.field(self.builder.use("o_" + ty), "type")


def ref_name(ty):
    """The setup binding of the borrow type of the type reference `ty` (spec.ref_)."""
    return "rf_" + ty


def refs():
    """The type references whose borrows the kit's functions take (spec.ref_) and those of the owning values they
    return (a test root reads one through a borrow: checks.py), in order."""
    out = []
    for f in spec.fns_for(KIT):
        borrowed = [spec.ref_inner(t) for _, t in f.params if spec.is_ref(t)]
        for ty in borrowed + ([f.ret] if spec.owns(f.ret) else []):
            if ty not in out:
                out.append(ty)
    return out


def handles():
    """The handles (spec.HANDLES) the kit builds: those whose kit functions it has."""
    names = {f.name for f in spec.fns_for(KIT)}
    return [h for h in spec.HANDLES.values() if h.name + "_new" in names]


def _ref_type(builder, ty):
    """The borrow type of the type reference `ty` (spec.ref_): a vec's, a union's, an option's or a counted type's own
    `ref`, a struct's lifetimes.atz `ref_type` (a plain record holding owned fields)."""
    if ty in spec.BUF_TYPES:
        return builder.field(builder.use("bytes_r"), "ref")
    if spec.is_shared(ty):
        return builder.field(builder.use("sh_" + spec.shared_inner(ty)), "ref")
    if spec.is_option(ty):
        return builder.field(builder.use("o_" + spec.option_inner(ty)), "ref")
    if spec.is_enum(ty):
        return builder.field(builder.use("ui_n_" + ty), "ref")
    return builder.call(builder.field(builder.use("lt"), "ref_type"), builder.use("s_" + ty))


def _by_value_order(structs):
    """The structs' fields, the enums and the options in an order where each comes after every type it holds by
    value (data is by value here: a struct, a union's payload and an option's element must be complete where they
    are held): (`"struct"`, struct), (`"enum"`, name), (`"option"`, element type reference) or (`"shared"`, the
    counted struct's name: a counted block's element is complete before its type is made)."""
    by_name = {s.name: s for s in structs}
    out, done = [], set()

    def held(ty):
        """The item the type reference `ty` names, if it is one that must be complete first."""
        if spec.is_option(ty):
            return ("option", spec.option_inner(ty))
        if spec.is_shared(ty):
            return ("shared", spec.shared_inner(ty))
        if spec.is_enum(ty):
            return ("enum", ty)
        if ty in by_name:
            return ("struct", ty)
        return None

    def visit(key):
        if key in done:
            return
        done.add(key)
        kind_, name = key
        if kind_ == "struct":
            deps = [ty for _, ty in by_name[name].fields]
        elif kind_ == "enum":
            deps = [ty for ty in spec.enum_named(name).payloads.values() if ty is not None]
        else:
            # an option's element, a counted struct
            deps = [name]
        for ty in deps:
            dep = held(ty)
            if dep is not None:
                visit(dep)
        out.append((kind_, by_name[name] if kind_ == "struct" else name))

    for n in spec.enums_for(KIT):
        visit(("enum", n.name))
    for ty in spec.options_for(KIT):
        visit(("option", ty))
    for st in structs:
        visit(("struct", st.name))
    return out


def _ret_t(sb, f):
    if f.fallible:
        return sb.builder.use("ut_" + spec.result_name(f.ret))
    return kit.ty_of(sb, f.ret)


def _union(builder, out, sb, name, variants):
    """The union-<target>.atz union `name`: `ut_<name>` its type, `u_<name>` its op value."""
    tags = [variant for variant, _ in variants]
    out.append(
        builder.let(
            "ud_" + name,
            builder.call(
                builder.field(builder.use("union"), "declare"), builder.tuple(*[builder.string(t) for t in tags])
            ),
        )
    )
    payloads = []
    for variant, payload in variants:
        if payload is None:
            ty = builder.field(builder.use("lib"), "unit")
        elif payload == "e":
            ty = builder.use("ut_e")
        elif payload == kit.STRING:
            ty = builder.use("t_text")
        else:
            ty = kit.ty_of(sb, payload)
        payloads.append(entry(variant, ty))
    out.append(
        builder.let(
            "ui_" + name,
            builder.call(
                builder.field(builder.use("union"), "impl"),
                builder.record(
                    entry("union", builder.field(builder.use("ud_" + name), "raw")),
                    entry("payloads", builder.record(*payloads)),
                ),
            ),
        )
    )
    out.append(builder.let("ut_" + name, builder.field(builder.use("ui_" + name), "type")))
    # the constructors map (a constant of lowering wrappers) cast to a host map once: each `get` of the constant
    # would convert the whole map again (a constant container of non-primitive elements converts per element)
    make_t = builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.types_lower_empty())
    out.append(
        builder.let("um_" + name, builder.module_builder.as_(builder.field(builder.use("ui_" + name), "make"), make_t))
    )
    ctors = [entry(t, builder.call_method(builder.use("um_" + name), "get", builder.string(t))) for t in tags]
    out.append(builder.let("u_" + name, builder.record(entry("type", builder.use("ut_" + name)), *ctors)))


def _text_setup(builder, out):
    """Binds the text bindings (TEXT_BINDINGS) into the setup block `out`."""
    lib = builder.use("lib")
    out.append(builder.let("slice", builder.import_local("slice", SLICE)))
    out.append(builder.let("vec", builder.import_local("vec", VEC)))
    out.append(builder.let("t_u8", builder.field(lib, "u8")))
    out.append(builder.let("str_r", builder.call(builder.field(builder.use("slice"), "type"), builder.use("t_u8"))))
    out.append(builder.let("t_text", builder.field(builder.use("str_r"), "type")))
    out.append(builder.let("str_of", builder.field(builder.use("str_r"), "of")))
    # binary data (spec.KIT_TYPES `bytes`) is a `str` too
    out.append(builder.let("t_bytes", builder.field(builder.use("str_r"), "type")))
    out.append(builder.let("bytes_r", builder.call(builder.field(builder.use("vec"), "type"), builder.use("t_u8"))))
    for name, field in [("bytes_t", "type"), ("t_sink", "mut"), ("bytes_new", "new")]:
        out.append(builder.let(name, builder.field(builder.use("bytes_r"), field)))
    # the owned buffers (spec.BUF_TYPES) are byte vecs
    for name in BUF_BINDINGS:
        out.append(builder.let(name, builder.use("bytes_t")))


def _tzdb_setup(builder, out):
    """Binds TZDB_BINDINGS into the setup block `out`: a `tzdb` is the record of `str` views on the kit's data
    (`_tzdb_data`), the names' bytes, the TZif data's and the index (a `slice(usize)` of positions, four per name:
    tzdb_module.flat_lets)."""
    lib = builder.use("lib")
    out.append(
        builder.let("tzdb_index_r", builder.call(builder.field(builder.use("slice"), "type"), builder.use("t_usize")))
    )
    out.append(builder.let("tzdb_index_of", builder.field(builder.use("tzdb_index_r"), "of")))
    out.append(builder.let("t_tzdb", builder.call(builder.field(lib, "record_declare"), builder.string("jiff_tzdb"))))
    fields = builder.record(
        entry("names", builder.use("t_text")),
        entry("data", builder.use("t_bytes")),
        entry("index", builder.field(builder.use("tzdb_index_r"), "type")),
    )
    out.append(
        builder.call(
            builder.field(lib, "record_impl"),
            builder.record(entry("rec", builder.use("t_tzdb")), entry("fields", fields)),
        )
    )


# The bundled time zone database's data (jiff-tzdb.atz's flat lists, tzdb_module.FLAT): (record field, list,
# element, view constructor).
TZDB_DATA = [
    ("names", "tzdb_name_bytes", "u8", "str_of"),
    ("data", "tzdb_data_bytes", "u8", "str_of"),
    ("index", "tzdb_index", "usize", "tzdb_index_of"),
]


def _tzdb_data(builder, x):
    """The bundled time zone database's data (jiff-tzdb.atz's flat lists, tzdb_module.lists), each list a
    `data_dep` (`<list>_dep`, its length `<list>_n`), the kit function `tzdb_bundled`'s (`_kit_body`)."""
    lib = builder.use("lib")
    x += tzdb_module.lists(builder)
    for _, values, elem, _ in TZDB_DATA:
        dep = builder.record(
            entry("name", builder.string("jiff_" + values)),
            entry("elem", builder.field(lib, elem)),
            entry("values", builder.use(values)),
        )
        x.append(builder.let(values + "_dep", builder.call(builder.field(lib, "data_dep"), dep)))
        x.append(builder.let(values + "_n", builder.field(builder.use(values), "len")))


def _kit_body(builder, body, f):
    """The body (statements) of the kit function `f` (text.py): a text is a `str`, a sink a `bytes_mut`."""
    v = builder.use

    def wrap(x, prim):
        return builder.call_method(x, "wrap", body.prim(prim))

    def index(name):
        """The core's i64 position parameter `name` as the view's usize index."""
        return builder.call_method(v(name), "wrap", body.usize())

    def length(name):
        return wrap(builder.field(v(name), "len"), "i64")

    def byte(t):
        return [
            builder.return_(builder.module_builder.as_(builder.call_method(v(t), "at", index("i")), body.prim("i32")))
        ]

    def sub(t):
        return [builder.return_(builder.call_method(v(t), "sub", builder.tuple(index("start"), index("end"))))]

    def usize(n):
        return builder.module_builder.as_(builder.number(n), body.usize())

    def tzdb_at(k):
        """The name `i`'s entry `k` in a `tzdb`'s index (kit.tzdb_entry)."""
        return builder.call_method(builder.field(v("db"), "index"), "at", kit.tzdb_entry(builder, index("i"), k, usize))

    def tzdb_view(field, k):
        return [
            builder.return_(
                builder.call_method(builder.field(v("db"), field), "sub", builder.tuple(tzdb_at(k), tzdb_at(k + 1)))
            )
        ]

    def buf_of(name):
        """A new byte vec holding the bytes of the view parameter `name`."""
        return [
            builder.let("out", builder.call(builder.lower(v("bytes_new")), builder.tuple())),
            builder.call_method(v("out"), "extend", v(name)),
            builder.return_(v("out")),
        ]

    def tzdb_data(field, values, _, of):
        """The field `field` of the record of views: the view on the data `values` (`_tzdb_data`)."""
        n = builder.module_builder.as_(builder.lower(builder.use(values + "_n")), body.usize())
        return entry(
            field,
            builder.module_builder.as_(
                builder.tuple(builder.call(builder.lower(builder.use(values + "_dep")), builder.tuple()), n),
                builder.lower(builder.use(of)),
            ),
        )

    bodies = {
        "text_len": lambda: [builder.return_(length("t"))],
        "text_byte": lambda: byte("t"),
        "text_sub": lambda: sub("t"),
        "bytes_len": lambda: [builder.return_(length("b"))],
        "bytes_byte": lambda: byte("b"),
        "bytes_text": lambda: sub("b"),
        "bytes_sub": lambda: sub("b"),
        "sink_push": lambda: [
            builder.call_method(v("w"), "push", builder.call_method(v("b"), "wrap", builder.lower(v("t_u8")))),
            builder.return_(length("w")),
        ],
        "sink_len": lambda: [builder.return_(length("w"))],
        "tzdb_len": lambda: [
            builder.return_(
                wrap(
                    builder.module_builder.operator_div(
                        builder.field(builder.field(v("db"), "index"), "len"), usize(kit.TZDB_STRIDE)
                    ),
                    "i64",
                )
            )
        ],
        "tzdb_name": lambda: tzdb_view("names", kit.TZDB_NAME),
        "tzdb_tzif": lambda: tzdb_view("data", kit.TZDB_TZIF),
        # the record of views on the kit's data (`_tzdb_data`)
        "tzdb_bundled": lambda: [
            builder.return_(
                builder.module_builder.as_(builder.record(*[tzdb_data(*d) for d in TZDB_DATA]), body.prim("tzdb"))
            )
        ],
        # an owned buffer (spec.BUF_TYPES) is a byte vec: a copy of the view's bytes, viewed as its slice
        "text_buf_of": lambda: buf_of("t"),
        "text_buf_text": lambda: [builder.return_(builder.call_method(v("b"), "slice", builder.tuple()))],
        "bytes_buf_of": lambda: buf_of("b"),
        "bytes_buf_bytes": lambda: [builder.return_(builder.call_method(v("b"), "slice", builder.tuple()))],
    }
    for h in handles():
        bodies.update(_handle_bodies(builder, body, h))
    return bodies[f.name]()


def _handle_bodies(builder, body, h):
    """{kit function: body} of the handle `h` (spec.handle): shared-llvm.atz's counted block of the owned struct,
    `new` moving it in, `clone` counting a borrow once more, `view` the view struct of the element (each buffer's
    slice, an option of one matched in place) or its field `h.field`."""
    v = builder.use
    sh = lambda f: builder.lower(builder.field(builder.use("sh_" + h.owned), f))  # noqa: E731
    elem = lambda: builder.call_method(v("h"), "get", builder.tuple())  # noqa: E731

    def viewed(name, ty):
        field = builder.field(elem(), name)
        if ty in spec.BUF_TYPES:
            return builder.call_method(field, "slice", builder.tuple())
        if spec.is_option(ty) and spec.option_inner(ty) in spec.BUF_TYPES:
            o = body.option(spec.view_of(spec.option_inner(ty)))
            some = builder.call(builder.field(o, "some"), builder.call_method(v("__b"), "slice", builder.tuple()))
            return builder.match_of(
                field,
                "__b",
                None,
                builder.entry("some", some),
                builder.entry("none", builder.call(builder.field(o, "none"), builder.tuple())),
            )
        return field

    if h.field is not None:
        view = builder.field(elem(), h.field)
    else:
        fields = spec.struct_named(h.owned).fields
        view = builder.module_builder.as_(
            builder.record(*[entry(n, viewed(n, ty)) for n, ty in fields]), body.struct(h.view)
        )
    return {
        h.name + "_new": lambda: [builder.return_(builder.call(sh("new"), v("value")))],
        h.name + "_clone": lambda: [builder.return_(builder.call(sh("clone"), v("h")))],
        h.name + "_view": lambda: [builder.return_(view)],
    }


def own_fns():
    """The kit's functions this module builds: all but the now area's."""
    return [f for f in spec.fns_for(KIT) if spec.area_of(f) != NOW]


def now_fns():
    """The now area's functions (jiff-now-<platform>.atz's)."""
    return [f for f in spec.fns_for(KIT) if spec.area_of(f) == NOW]


def _now_ops():
    """The ops the now area's core functions use."""
    return sorted({n for f in now_fns() if not spec.is_kit_fn(f) for n in core.ops(f, REPR)})


def now_calls():
    """The functions of this module the now area's functions call (exported as `fns`)."""
    now = {f.name for f in now_fns()}
    return sorted({n[len("f_") :] for n in _now_ops() if n.startswith("f_")} - now)


def now_texts():
    """The text constants (core.text_ops) the now area's functions use (exported as `texts`)."""
    return [n for n in _now_ops() if core.is_text_op(n)]


def _kit_fns(builder, body):
    """{kit function name: its staged body} of this module's kit functions (`_kit_body`)."""
    return {
        g.name: builder.stage(builder.sequence(*_kit_body(builder, body, g))) for g in own_fns() if spec.is_kit_fn(g)
    }


def _printer_body(builder, body, f):
    """The exported form of the printer `f`: calls it, then yields the `str` view of what it appended to its
    buffer (a fallible printer's in the result union spec.PRINTER_RESULT, or its error)."""
    (w,) = [n for n, ty in f.params if ty == "sink"]
    args = [builder.use(n) for n, _ in f.params]
    call = builder.call(body.fn(f.name), args[0] if len(args) == 1 else builder.tuple(*args))

    def view():
        return builder.call_method(
            builder.call_method(builder.use(w), "slice", builder.tuple()),
            "sub",
            builder.tuple(builder.use("start"), builder.field(builder.use(w), "len")),
        )

    if not f.fallible:
        return builder.sequence(
            builder.let("start", builder.field(builder.use(w), "len")), call, builder.return_(view())
        )

    printed = kit.printer_result(builder, lambda: body.union(spec.PRINTER_RESULT), call, view())
    return builder.sequence(builder.let("start", builder.field(builder.use(w), "len")), builder.return_(printed))


TEXT_TO_STRING_CALLS = ["text_len", "tzif_utf8_valid"]


def _text_to_string(builder, body):
    """The body of `text_to_string(t)`: `t` itself when its bytes are UTF-8, else `text_invalid_utf8`."""
    r = lambda: body.union(spec.PRINTER_RESULT)  # noqa: E731
    errs = lambda: body.union("e")  # noqa: E731
    zero = tm.int_const(builder, 0, lambda: body.prim("i64"))
    valid = builder.call(
        body.fn("tzif_utf8_valid"),
        builder.tuple(builder.use("t"), zero, builder.call(body.fn("text_len"), builder.use("t"))),
    )
    invalid = builder.module_builder.as_(
        builder.call(builder.field(errs(), "text_invalid_utf8"), builder.tuple()), builder.field(errs(), "type")
    )
    ok = builder.module_builder.as_(
        builder.call(builder.field(r(), "ok"), builder.use("t")), builder.field(r(), "type")
    )
    return builder.sequence(
        builder.return_(
            builder.if_else(
                valid,
                ok,
                builder.module_builder.as_(
                    builder.call(builder.field(r(), "err"), invalid), builder.field(r(), "type")
                ),
            )
        )
    )


def printers(fns):
    """The printers among `fns` the kit exports (by their public form)."""
    return [f for f in fns if spec.is_printer(f) and kit.exported(f)]


def setup_names():
    """The setup block's bindings, the module level's too (exported as `setup`): the types."""
    out = ["t_" + prim for prim in BOUND_PRIMS] + TEXT_BINDINGS + ["t_bytes"] + BUF_BINDINGS + TZDB_BINDINGS
    out += ["fn_t_text_to_string"]
    out += ["s_" + s.name for s in spec.structs_for(REPR, KIT)]
    out += ["u_" + name for name, _ in kit.enums(KIT) + kit.unions(KIT)]
    out += ["o_" + ty for ty in spec.options_for(KIT)]
    out += ["sh_" + h.owned for h in handles()] + [ref_name(ty) for ty in refs()]
    out += ["fn_t_" + f.name for f in spec.fns_for(KIT)]
    out += ["fn_tp_" + f.name for f in printers(spec.fns_for(KIT))]
    return out


def _core_imports(builder):
    """The bindings `jiff_<area>` of the core modules of this module's areas."""
    return [
        builder.let("jiff_" + a, builder.import_local("jiff_" + a, core.file_of(a)))
        for a in table.AREAS
        if KIT in table.kits_of(a) and a != NOW
    ]


def declare(builder, x, f):
    """Declares the function dependency `fn_<f>` (its body given by `impl`)."""
    declared = builder.record(
        entry("name", builder.string("jiff_" + f.name)),
        entry("params", builder.tuple(*[builder.string(n) for n, _ in f.params])),
        entry("ty", builder.use("fn_t_" + f.name)),
    )
    x.append(builder.let("fn_" + f.name, builder.call(builder.field(builder.use("lib"), "func_declare"), declared)))


def impl(builder, x, name, staged):
    """Implements the function dependency `name` with the staged body `staged`."""
    dep = builder.record(entry("dep", builder.use(name)), entry("body", staged))
    x.append(builder.let(name, builder.call(builder.field(builder.use("lib"), "func_impl"), dep)))


def impl_fns(builder, x, body, fns, kit_fns):
    """Implements `fns` (declared): a kit function by its body in `kit_fns`, another by its core function; then
    declares and implements the exported form of each printer among them."""
    for f in fns:
        if spec.is_kit_fn(f):
            impl(builder, x, "fn_" + f.name, kit_fns[f.name])
        else:
            impl(
                builder,
                x,
                "fn_" + f.name,
                builder.stage(builder.sequence(builder.return_(kit.core_call(builder, body, f, REPR)))),
            )
    for f in printers(fns):
        declared = builder.record(
            entry("name", builder.string("jiff_" + f.name + "_str")),
            entry("params", builder.tuple(*[builder.string(n) for n, _ in f.params])),
            entry("ty", builder.use("fn_tp_" + f.name)),
        )
        x.append(
            builder.let("fnp_" + f.name, builder.call(builder.field(builder.use("lib"), "func_declare"), declared))
        )
        impl(builder, x, "fnp_" + f.name, builder.stage(_printer_body(builder, body, f)))


def fn_exports(builder, fns):
    """The exports of `fns`: each exported function (a printer by its public form) and its type."""
    public = [f for f in fns if kit.exported(f)]
    out = [builder.entry(f.name, builder.use(("fnp_" if spec.is_printer(f) else "fn_") + f.name)) for f in public]
    out += [
        entry("fn_t_" + f.name, builder.use(("fn_tp_" if spec.is_printer(f) else "fn_t_") + f.name)) for f in public
    ]
    return out


def module(builder):
    sb = SetupBody(builder)
    structs = spec.structs_for(REPR, KIT)
    setup = [
        builder.let("lib", builder.import_local("lib", LIB)),
        builder.let("union", builder.import_local("union", UNION)),
    ]
    setup.append(builder.let("option", builder.import_local("option", OPTION)))
    setup.append(builder.let("shared", builder.import_local("shared", SHARED)))
    setup.append(builder.let("lt", builder.import_local("lifetimes", LIFETIMES)))
    for prim in BOUND_PRIMS:
        setup.append(builder.let("t_" + prim, builder.field(builder.use("lib"), prim)))
    _text_setup(builder, setup)
    _tzdb_setup(builder, setup)
    for s in structs:
        setup.append(
            builder.let(
                "s_" + s.name,
                builder.call(builder.field(builder.use("lib"), "record_declare"), builder.string("jiff_" + s.name)),
            )
        )
    for kind_, item in _by_value_order(structs):
        if kind_ == "enum":
            _union(builder, setup, sb, "n_" + item, kit.enums_by_name(KIT)[item])
        elif kind_ == "option":
            setup.append(
                builder.let(
                    "o_" + item, builder.call(builder.field(builder.use("option"), "type"), kit.ty_of(sb, item))
                )
            )
        elif kind_ == "shared":
            setup.append(
                builder.let(
                    "sh_" + item, builder.call(builder.field(builder.use("shared"), "type"), builder.use("s_" + item))
                )
            )
        else:
            fields = builder.record(*[entry(n, kit.ty_of(sb, ty)) for n, ty in item.fields])
            setup.append(
                builder.call(
                    builder.field(builder.use("lib"), "record_impl"),
                    builder.record(entry("rec", builder.use("s_" + item.name)), entry("fields", fields)),
                )
            )
    for name, variants in kit.unions(KIT):
        _union(builder, setup, sb, name, variants)
    for ty in refs():
        setup.append(builder.let(ref_name(ty), _ref_type(builder, ty)))
    for f in spec.fns_for(KIT):
        params = [kit.ty_of(sb, ty) for _, ty in f.params]
        setup.append(builder.let("fn_t_" + f.name, kit.fn_t(builder, "lib", params, _ret_t(sb, f))))
        if spec.is_printer(f) and kit.exported(f):
            printed = builder.use("ut_" + spec.PRINTER_RESULT) if f.fallible else builder.use("t_text")
            params = [kit.ty_of(sb, ty) for _, ty in f.params]
            setup.append(builder.let("fn_tp_" + f.name, kit.fn_t(builder, "lib", params, printed)))
    names = [f.name for f in spec.fns_for(KIT)]
    assert all(n in names for n in TEXT_TO_STRING_CALLS) and spec.fallible_printers(KIT), KIT
    setup.append(
        builder.let(
            "fn_t_text_to_string",
            kit.fn_t(builder, "lib", [builder.use("t_text")], builder.use("ut_" + spec.PRINTER_RESULT)),
        )
    )
    exported = setup_names()
    setup.append(builder.return_(builder.record(*[entry(n, builder.use(n)) for n in exported])))

    x = [*_core_imports(builder), builder.let("lib", builder.import_local("lib", LIB))]
    x.append(builder.let("k", builder.lower(builder.module_builder.sequence(setup))))
    for n in exported:
        x.append(builder.let(n, builder.field(builder.use("k"), n)))
    for name in core.text_ops():
        # a text constant of the bodies (core.Ctx.text_k): its bytes, a data dependency
        dep = builder.record(
            entry("name", builder.string("jiff_" + name)), entry("text", builder.string(core.text_of_op(name)))
        )
        x.append(builder.let(name, builder.call(builder.field(builder.use("lib"), "cstr_dep"), dep)))
    for f in own_fns():
        declare(builder, x, f)
    body = Body(builder)
    _tzdb_data(builder, x)
    impl_fns(builder, x, body, own_fns(), _kit_fns(builder, body))
    declared = builder.record(
        entry("name", builder.string("jiff_text_to_string")),
        entry("params", builder.tuple(builder.string("t"))),
        entry("ty", builder.use("fn_t_text_to_string")),
    )
    x.append(
        builder.let("fn_text_to_string", builder.call(builder.field(builder.use("lib"), "func_declare"), declared))
    )
    impl(builder, x, "fn_text_to_string", builder.stage(_text_to_string(builder, body)))
    exports = fn_exports(builder, own_fns())
    exports += [entry(TEXT_EXPORTS.get(n, n), builder.use(n)) for n in TEXT_BINDINGS]
    exports += [
        entry("text_to_string", builder.use("fn_text_to_string")),
        entry("fn_t_text_to_string", builder.use("fn_t_text_to_string")),
    ]
    exports += [entry("tzdb", builder.use("t_tzdb"))]
    exports += [entry(s.name, builder.use("s_" + s.name)) for s in structs]
    exports += [entry(n.name, builder.use("u_n_" + n.name)) for n in spec.enums_for(KIT)]
    exports += [entry(name, builder.use("u_" + name)) for name, _ in kit.unions(KIT)]
    exports += [entry("o_" + ty, builder.use("o_" + ty)) for ty in spec.options_for(KIT)]
    # what the now area's module builds on (now_native.py)
    exports += [entry("setup", builder.use("k"))]
    exports += [entry("fns", builder.record(*[entry(n, builder.use("fn_" + n)) for n in now_calls()]))]
    exports += [entry("texts", builder.record(*[entry(n, builder.use(n)) for n in now_texts()]))]
    x.append(builder.return_(builder.record(*exports)))
    return x
