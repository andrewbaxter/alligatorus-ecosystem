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
from ..eco_mb import p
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

    def __init__(self, e):
        self.e = e

    def _lo(self, name):
        return self.e.lower(self.e.v(name))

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
        return self.e.lower(self.e.fld(self.e.v("sh_" + name), "type"))

    def union(self, name):
        return self._lo("u_" + name)

    def enum_type(self, name):
        return self.e.lower(self.e.fld(self.e.v("u_n_" + name), "type"))

    def option(self, ty):
        return self._lo("o_" + ty)

    def option_type(self, ty):
        return self.e.lower(self.e.fld(self.e.v("o_" + ty), "type"))

    def fn(self, name):
        return self._lo("fn_" + name)

    def param(self, name):
        return self.e.v(name)

    def text_const(self, value):
        """A `str` over the constant's `cstr_dep` (bound at the module level, before the functions)."""
        return self.e.mb.as_(self.e.call(self._lo(core.text_op(value)), self.e.tup()), self._lo("str_of"))

    def core(self, area):
        return self._lo("jiff_" + area)


class SetupBody:
    """The setup block's own bindings, where the types are made."""

    def __init__(self, e):
        self.e = e

    def prim(self, prim):
        if prim == "i128":
            return self.e.v("t_i128")
        if spec.is_kit_type(prim):
            return self.e.v("t_" + prim)
        return self.e.v("t_" + PRIMS[prim])

    def struct(self, name):
        return self.e.v("s_" + name)

    def ref_type(self, ty):
        return self.e.v(ref_name(ty))

    def shared_type(self, name):
        return self.e.fld(self.e.v("sh_" + name), "type")

    def enum_type(self, name):
        return self.e.v("ut_n_" + name)

    def option_type(self, ty):
        return self.e.fld(self.e.v("o_" + ty), "type")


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


def _ref_type(e, ty):
    """The borrow type of the type reference `ty` (spec.ref_): a vec's, a union's, an option's or a counted type's own
    `ref`, a struct's lifetimes.atz `ref_type` (a plain record holding owned fields)."""
    if ty in spec.BUF_TYPES:
        return e.fld(e.v("bytes_r"), "ref")
    if spec.is_shared(ty):
        return e.fld(e.v("sh_" + spec.shared_inner(ty)), "ref")
    if spec.is_option(ty):
        return e.fld(e.v("o_" + spec.option_inner(ty)), "ref")
    if spec.is_enum(ty):
        return e.fld(e.v("ui_n_" + ty), "ref")
    return e.call(e.fld(e.v("lt"), "ref_type"), e.v("s_" + ty))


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
        return sb.e.v("ut_" + spec.result_name(f.ret))
    return kit.ty_of(sb, f.ret)


def _union(e, out, sb, name, variants):
    """The union-<target>.atz union `name`: `ut_<name>` its type, `u_<name>` its op value."""
    tags = [variant for variant, _ in variants]
    out.append(e.let("ud_" + name, e.call(e.fld(e.v("union"), "declare"), e.tup(*[e.s(t) for t in tags]))))
    payloads = []
    for variant, payload in variants:
        if payload is None:
            ty = e.fld(e.v("lib"), "unit")
        elif payload == "e":
            ty = e.v("ut_e")
        elif payload == kit.STRING:
            ty = e.v("t_text")
        else:
            ty = kit.ty_of(sb, payload)
        payloads.append(p(variant, ty))
    out.append(
        e.let(
            "ui_" + name,
            e.call(
                e.fld(e.v("union"), "impl"),
                e.rec(p("union", e.fld(e.v("ud_" + name), "raw")), p("payloads", e.rec(*payloads))),
            ),
        )
    )
    out.append(e.let("ut_" + name, e.fld(e.v("ui_" + name), "type")))
    # the constructors map (a constant of lowering wrappers) cast to a host map once: each `get` of the constant
    # would convert the whole map again (a constant container of non-primitive elements converts per element)
    make_t = e.map_type(e.mb.types_constkey(), e.mb.types_lower_empty())
    out.append(e.let("um_" + name, e.mb.as_(e.fld(e.v("ui_" + name), "make"), make_t)))
    ctors = [p(t, e.call_m(e.v("um_" + name), "get", e.s(t))) for t in tags]
    out.append(e.let("u_" + name, e.rec(p("type", e.v("ut_" + name)), *ctors)))


def _text_setup(e, out):
    """Binds the text bindings (TEXT_BINDINGS) into the setup block `out`."""
    lib = e.v("lib")
    out.append(e.let("slice", e.import_local("slice", SLICE)))
    out.append(e.let("vec", e.import_local("vec", VEC)))
    out.append(e.let("t_u8", e.fld(lib, "u8")))
    out.append(e.let("str_r", e.call(e.fld(e.v("slice"), "type"), e.v("t_u8"))))
    out.append(e.let("t_text", e.fld(e.v("str_r"), "type")))
    out.append(e.let("str_of", e.fld(e.v("str_r"), "of")))
    # binary data (spec.KIT_TYPES `bytes`) is a `str` too
    out.append(e.let("t_bytes", e.fld(e.v("str_r"), "type")))
    out.append(e.let("bytes_r", e.call(e.fld(e.v("vec"), "type"), e.v("t_u8"))))
    for name, field in [("bytes_t", "type"), ("t_sink", "mut"), ("bytes_new", "new")]:
        out.append(e.let(name, e.fld(e.v("bytes_r"), field)))
    # the owned buffers (spec.BUF_TYPES) are byte vecs
    for name in BUF_BINDINGS:
        out.append(e.let(name, e.v("bytes_t")))


def _tzdb_setup(e, out):
    """Binds TZDB_BINDINGS into the setup block `out`: a `tzdb` is the record of `str` views on the kit's data
    (`_tzdb_data`), the names' bytes, the TZif data's and the index (a `slice(usize)` of positions, four per name:
    tzdb_module.flat_lets)."""
    lib = e.v("lib")
    out.append(e.let("tzdb_index_r", e.call(e.fld(e.v("slice"), "type"), e.v("t_usize"))))
    out.append(e.let("tzdb_index_of", e.fld(e.v("tzdb_index_r"), "of")))
    out.append(e.let("t_tzdb", e.call(e.fld(lib, "record_declare"), e.s("jiff_tzdb"))))
    fields = e.rec(p("names", e.v("t_text")), p("data", e.v("t_bytes")), p("index", e.fld(e.v("tzdb_index_r"), "type")))
    out.append(e.call(e.fld(lib, "record_impl"), e.rec(p("rec", e.v("t_tzdb")), p("fields", fields))))


# The bundled time zone database's data (jiff-tzdb.atz's flat lists, tzdb_module.FLAT): (record field, list,
# element, view constructor).
TZDB_DATA = [
    ("names", "tzdb_name_bytes", "u8", "str_of"),
    ("data", "tzdb_data_bytes", "u8", "str_of"),
    ("index", "tzdb_index", "usize", "tzdb_index_of"),
]


def _tzdb_data(e, x):
    """The bundled time zone database's data (jiff-tzdb.atz's flat lists, tzdb_module.lists), each list a
    `data_dep` (`<list>_dep`, its length `<list>_n`), the kit function `tzdb_bundled`'s (`_kit_body`)."""
    lib = e.v("lib")
    x += tzdb_module.lists(e)
    for _, values, elem, _ in TZDB_DATA:
        dep = e.rec(p("name", e.s("jiff_" + values)), p("elem", e.fld(lib, elem)), p("values", e.v(values)))
        x.append(e.let(values + "_dep", e.call(e.fld(lib, "data_dep"), dep)))
        x.append(e.let(values + "_n", e.fld(e.v(values), "len")))


def _kit_body(e, body, f):
    """The body (statements) of the kit function `f` (text.py): a text is a `str`, a sink a `bytes_mut`."""
    v = e.v

    def wrap(x, prim):
        return e.call_m(x, "wrap", body.prim(prim))

    def index(name):
        """The core's i64 position parameter `name` as the view's usize index."""
        return e.call_m(v(name), "wrap", body.usize())

    def length(name):
        return wrap(e.fld(v(name), "len"), "i64")

    def byte(t):
        return [e.ret(e.mb.as_(e.call_m(v(t), "at", index("i")), body.prim("i32")))]

    def sub(t):
        return [e.ret(e.call_m(v(t), "sub", e.tup(index("start"), index("end"))))]

    def usize(n):
        return e.mb.as_(e.n(n), body.usize())

    def tzdb_at(k):
        """The name `i`'s entry `k` in a `tzdb`'s index (kit.tzdb_entry)."""
        return e.call_m(e.fld(v("db"), "index"), "at", kit.tzdb_entry(e, index("i"), k, usize))

    def tzdb_view(field, k):
        return [e.ret(e.call_m(e.fld(v("db"), field), "sub", e.tup(tzdb_at(k), tzdb_at(k + 1))))]

    def buf_of(name):
        """A new byte vec holding the bytes of the view parameter `name`."""
        return [
            e.let("out", e.call(e.lower(v("bytes_new")), e.tup())),
            e.call_m(v("out"), "extend", v(name)),
            e.ret(v("out")),
        ]

    def tzdb_data(field, values, _, of):
        """The field `field` of the record of views: the view on the data `values` (`_tzdb_data`)."""
        n = e.mb.as_(e.lower(e.v(values + "_n")), body.usize())
        return p(field, e.mb.as_(e.tup(e.call(e.lower(e.v(values + "_dep")), e.tup()), n), e.lower(e.v(of))))

    bodies = {
        "text_len": lambda: [e.ret(length("t"))],
        "text_byte": lambda: byte("t"),
        "text_sub": lambda: sub("t"),
        "bytes_len": lambda: [e.ret(length("b"))],
        "bytes_byte": lambda: byte("b"),
        "bytes_text": lambda: sub("b"),
        "bytes_sub": lambda: sub("b"),
        "sink_push": lambda: [
            e.call_m(v("w"), "push", e.call_m(v("b"), "wrap", e.lower(v("t_u8")))),
            e.ret(length("w")),
        ],
        "sink_len": lambda: [e.ret(length("w"))],
        "tzdb_len": lambda: [
            e.ret(wrap(e.mb.operator_div(e.fld(e.fld(v("db"), "index"), "len"), usize(kit.TZDB_STRIDE)), "i64"))
        ],
        "tzdb_name": lambda: tzdb_view("names", kit.TZDB_NAME),
        "tzdb_tzif": lambda: tzdb_view("data", kit.TZDB_TZIF),
        # the record of views on the kit's data (`_tzdb_data`)
        "tzdb_bundled": lambda: [e.ret(e.mb.as_(e.rec(*[tzdb_data(*d) for d in TZDB_DATA]), body.prim("tzdb")))],
        # an owned buffer (spec.BUF_TYPES) is a byte vec: a copy of the view's bytes, viewed as its slice
        "text_buf_of": lambda: buf_of("t"),
        "text_buf_text": lambda: [e.ret(e.call_m(v("b"), "slice", e.tup()))],
        "bytes_buf_of": lambda: buf_of("b"),
        "bytes_buf_bytes": lambda: [e.ret(e.call_m(v("b"), "slice", e.tup()))],
    }
    for h in handles():
        bodies.update(_handle_bodies(e, body, h))
    return bodies[f.name]()


def _handle_bodies(e, body, h):
    """{kit function: body} of the handle `h` (spec.handle): shared-llvm.atz's counted block of the owned struct,
    `new` moving it in, `clone` counting a borrow once more, `view` the view struct of the element (each buffer's
    slice, an option of one matched in place) or its field `h.field`."""
    v = e.v
    sh = lambda f: e.lower(e.fld(e.v("sh_" + h.owned), f))  # noqa: E731
    elem = lambda: e.call_m(v("h"), "get", e.tup())  # noqa: E731

    def viewed(name, ty):
        field = e.fld(elem(), name)
        if ty in spec.BUF_TYPES:
            return e.call_m(field, "slice", e.tup())
        if spec.is_option(ty) and spec.option_inner(ty) in spec.BUF_TYPES:
            o = body.option(spec.view_of(spec.option_inner(ty)))
            some = e.call(e.fld(o, "some"), e.call_m(v("__b"), "slice", e.tup()))
            return e.match_of(field, "__b", None, e.p("some", some), e.p("none", e.call(e.fld(o, "none"), e.tup())))
        return field

    if h.field is not None:
        view = e.fld(elem(), h.field)
    else:
        fields = spec.struct_named(h.owned).fields
        view = e.mb.as_(e.rec(*[p(n, viewed(n, ty)) for n, ty in fields]), body.struct(h.view))
    return {
        h.name + "_new": lambda: [e.ret(e.call(sh("new"), v("value")))],
        h.name + "_clone": lambda: [e.ret(e.call(sh("clone"), v("h")))],
        h.name + "_view": lambda: [e.ret(view)],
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


def _kit_fns(e, body):
    """{kit function name: its staged body} of this module's kit functions (`_kit_body`)."""
    return {g.name: e.stage(e.seq(*_kit_body(e, body, g))) for g in own_fns() if spec.is_kit_fn(g)}


def _printer_body(e, body, f):
    """The exported form of the printer `f`: calls it, then yields the `str` view of what it appended to its
    buffer (a fallible printer's in the result union spec.PRINTER_RESULT, or its error)."""
    (w,) = [n for n, ty in f.params if ty == "sink"]
    args = [e.v(n) for n, _ in f.params]
    call = e.call(body.fn(f.name), args[0] if len(args) == 1 else e.tup(*args))

    def view():
        return e.call_m(e.call_m(e.v(w), "slice", e.tup()), "sub", e.tup(e.v("start"), e.fld(e.v(w), "len")))

    if not f.fallible:
        return e.seq(e.let("start", e.fld(e.v(w), "len")), call, e.ret(view()))

    printed = kit.printer_result(e, lambda: body.union(spec.PRINTER_RESULT), call, view())
    return e.seq(e.let("start", e.fld(e.v(w), "len")), e.ret(printed))


TEXT_TO_STRING_CALLS = ["text_len", "tzif_utf8_valid"]


def _text_to_string(e, body):
    """The body of `text_to_string(t)`: `t` itself when its bytes are UTF-8, else `text_invalid_utf8`."""
    r = lambda: body.union(spec.PRINTER_RESULT)  # noqa: E731
    errs = lambda: body.union("e")  # noqa: E731
    zero = tm.int_const(e, 0, lambda: body.prim("i64"))
    valid = e.call(body.fn("tzif_utf8_valid"), e.tup(e.v("t"), zero, e.call(body.fn("text_len"), e.v("t"))))
    invalid = e.mb.as_(e.call(e.fld(errs(), "text_invalid_utf8"), e.tup()), e.fld(errs(), "type"))
    ok = e.mb.as_(e.call(e.fld(r(), "ok"), e.v("t")), e.fld(r(), "type"))
    return e.seq(e.ret(e.if_else(valid, ok, e.mb.as_(e.call(e.fld(r(), "err"), invalid), e.fld(r(), "type")))))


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


def _core_imports(e):
    """The bindings `jiff_<area>` of the core modules of this module's areas."""
    return [
        e.let("jiff_" + a, e.import_local("jiff_" + a, core.file_of(a)))
        for a in table.AREAS
        if KIT in table.kits_of(a) and a != NOW
    ]


def declare(e, x, f):
    """Declares the function dependency `fn_<f>` (its body given by `impl`)."""
    declared = e.rec(
        p("name", e.s("jiff_" + f.name)),
        p("params", e.tup(*[e.s(n) for n, _ in f.params])),
        p("ty", e.v("fn_t_" + f.name)),
    )
    x.append(e.let("fn_" + f.name, e.call(e.fld(e.v("lib"), "func_declare"), declared)))


def impl(e, x, name, staged):
    """Implements the function dependency `name` with the staged body `staged`."""
    dep = e.rec(p("dep", e.v(name)), p("body", staged))
    x.append(e.let(name, e.call(e.fld(e.v("lib"), "func_impl"), dep)))


def impl_fns(e, x, body, fns, kit_fns):
    """Implements `fns` (declared): a kit function by its body in `kit_fns`, another by its core function; then
    declares and implements the exported form of each printer among them."""
    for f in fns:
        if spec.is_kit_fn(f):
            impl(e, x, "fn_" + f.name, kit_fns[f.name])
        else:
            impl(e, x, "fn_" + f.name, e.stage(e.seq(e.ret(kit.core_call(e, body, f, REPR)))))
    for f in printers(fns):
        declared = e.rec(
            p("name", e.s("jiff_" + f.name + "_str")),
            p("params", e.tup(*[e.s(n) for n, _ in f.params])),
            p("ty", e.v("fn_tp_" + f.name)),
        )
        x.append(e.let("fnp_" + f.name, e.call(e.fld(e.v("lib"), "func_declare"), declared)))
        impl(e, x, "fnp_" + f.name, e.stage(_printer_body(e, body, f)))


def fn_exports(e, fns):
    """The exports of `fns`: each exported function (a printer by its public form) and its type."""
    public = [f for f in fns if kit.exported(f)]
    out = [e.p(f.name, e.v(("fnp_" if spec.is_printer(f) else "fn_") + f.name)) for f in public]
    out += [p("fn_t_" + f.name, e.v(("fn_tp_" if spec.is_printer(f) else "fn_t_") + f.name)) for f in public]
    return out


def module(e):
    sb = SetupBody(e)
    structs = spec.structs_for(REPR, KIT)
    setup = [e.let("lib", e.import_local("lib", LIB)), e.let("union", e.import_local("union", UNION))]
    setup.append(e.let("option", e.import_local("option", OPTION)))
    setup.append(e.let("shared", e.import_local("shared", SHARED)))
    setup.append(e.let("lt", e.import_local("lifetimes", LIFETIMES)))
    for prim in BOUND_PRIMS:
        setup.append(e.let("t_" + prim, e.fld(e.v("lib"), prim)))
    _text_setup(e, setup)
    _tzdb_setup(e, setup)
    for s in structs:
        setup.append(e.let("s_" + s.name, e.call(e.fld(e.v("lib"), "record_declare"), e.s("jiff_" + s.name))))
    for kind_, item in _by_value_order(structs):
        if kind_ == "enum":
            _union(e, setup, sb, "n_" + item, kit.enums_by_name(KIT)[item])
        elif kind_ == "option":
            setup.append(e.let("o_" + item, e.call(e.fld(e.v("option"), "type"), kit.ty_of(sb, item))))
        elif kind_ == "shared":
            setup.append(e.let("sh_" + item, e.call(e.fld(e.v("shared"), "type"), e.v("s_" + item))))
        else:
            fields = e.rec(*[p(n, kit.ty_of(sb, ty)) for n, ty in item.fields])
            setup.append(
                e.call(e.fld(e.v("lib"), "record_impl"), e.rec(p("rec", e.v("s_" + item.name)), p("fields", fields)))
            )
    for name, variants in kit.unions(KIT):
        _union(e, setup, sb, name, variants)
    for ty in refs():
        setup.append(e.let(ref_name(ty), _ref_type(e, ty)))
    for f in spec.fns_for(KIT):
        params = [kit.ty_of(sb, ty) for _, ty in f.params]
        setup.append(e.let("fn_t_" + f.name, kit.fn_t(e, "lib", params, _ret_t(sb, f))))
        if spec.is_printer(f) and kit.exported(f):
            printed = e.v("ut_" + spec.PRINTER_RESULT) if f.fallible else e.v("t_text")
            params = [kit.ty_of(sb, ty) for _, ty in f.params]
            setup.append(e.let("fn_tp_" + f.name, kit.fn_t(e, "lib", params, printed)))
    names = [f.name for f in spec.fns_for(KIT)]
    assert all(n in names for n in TEXT_TO_STRING_CALLS) and spec.fallible_printers(KIT), KIT
    setup.append(e.let("fn_t_text_to_string", kit.fn_t(e, "lib", [e.v("t_text")], e.v("ut_" + spec.PRINTER_RESULT))))
    exported = setup_names()
    setup.append(e.ret(e.rec(*[p(n, e.v(n)) for n in exported])))

    x = [*_core_imports(e), e.let("lib", e.import_local("lib", LIB))]
    x.append(e.let("k", e.lower(e.mb.seq(setup))))
    for n in exported:
        x.append(e.let(n, e.fld(e.v("k"), n)))
    for name in core.text_ops():
        # a text constant of the bodies (core.Ctx.text_k): its bytes, a data dependency
        dep = e.rec(p("name", e.s("jiff_" + name)), p("text", e.s(core.text_of_op(name))))
        x.append(e.let(name, e.call(e.fld(e.v("lib"), "cstr_dep"), dep)))
    for f in own_fns():
        declare(e, x, f)
    body = Body(e)
    _tzdb_data(e, x)
    impl_fns(e, x, body, own_fns(), _kit_fns(e, body))
    declared = e.rec(
        p("name", e.s("jiff_text_to_string")), p("params", e.tup(e.s("t"))), p("ty", e.v("fn_t_text_to_string"))
    )
    x.append(e.let("fn_text_to_string", e.call(e.fld(e.v("lib"), "func_declare"), declared)))
    impl(e, x, "fn_text_to_string", e.stage(_text_to_string(e, body)))
    exports = fn_exports(e, own_fns())
    exports += [p(TEXT_EXPORTS.get(n, n), e.v(n)) for n in TEXT_BINDINGS]
    exports += [p("text_to_string", e.v("fn_text_to_string")), p("fn_t_text_to_string", e.v("fn_t_text_to_string"))]
    exports += [p("tzdb", e.v("t_tzdb"))]
    exports += [p(s.name, e.v("s_" + s.name)) for s in structs]
    exports += [p(n.name, e.v("u_n_" + n.name)) for n in spec.enums_for(KIT)]
    exports += [p(name, e.v("u_" + name)) for name, _ in kit.unions(KIT)]
    exports += [p("o_" + ty, e.v("o_" + ty)) for ty in spec.options_for(KIT)]
    # what the now area's module builds on (now_native.py)
    exports += [p("setup", e.v("k"))]
    exports += [p("fns", e.rec(*[p(n, e.v("fn_" + n)) for n in now_calls()]))]
    exports += [p("texts", e.rec(*[p(n, e.v(n)) for n in now_texts()]))]
    x.append(e.ret(e.rec(*exports)))
    return x
