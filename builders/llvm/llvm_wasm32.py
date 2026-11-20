"""llvm-wasm32.atz: the llvm target's wasm32 extension, what LLVM IR offers on wasm32 only, over the target built for
wasm32 (llvm-ir-22-wasm32.atz). A module using it imports it beside the target; registry.py builds it for wasm32
only, so a module built for another triple cannot import it.

- `import_fn({module, name, ty})`: a function the host provides (a wasm import: `name` of the host module `module`),
  an extern under the symbol `"<module>.<name>"` whose declaration carries the import's attributes
  (`wasm-import-module`, `wasm-import-name`); the render of a module using it carries the `other` metadata `{type:
  "wasm-import", value: {module, name}}` once, the host functions the module's host must provide (`host_imports`).
  `import_t` is the type its empty value is (a const function, for a library building imports in host code;
  `h_import_t` the host function under it).
- `export_host_fn`: the target's `export_fn` also exported to the host under its name (`wasm-export-name`). Its
  parameters and result are scalars (an integer, a float or a pointer; void as a result): a host export is a
  boundary whose two sides may disagree on how an aggregate passes (platform-browser.atz links the module's IR under
  the multivalue ABI and its C runtime under the default one; see its doc), so an aggregate parameter or result, a
  throwing function's ABI result included, is a compile error (the target's `abi_aggregates`).
- `host_imports(meta)`: the `{module, name}` of each import a render's metadata names, in the render's order, each
  once as the render has it (it dedupes nothing).
- `memory_size` and `memory_grow`: the linear memory's size and its growth (`memory.size`, `memory.grow`), LLVM's wasm
  intrinsics as externs: `memory_size(mem)` the size of the memory `mem` (an `i32` constant, 0 for the module's one)
  in 64 KiB pages, `memory_grow((mem, pages))` grows it by `pages` and yields the size before, or -1 when it cannot
  grow (both `isize`)."""

from ..core import meta
from ..eco_mb import p
from .. import target_mb as tm
from ..target_mb import a, str_, ty

FILE = "llvm-wasm32.atz"
# the `other` metadata type of an import
IMPORT_META = "wasm-import"


def _import_t(e):
    return e.rec(p("module", str_(e)), p("name", str_(e)), p("ty", ty(e)))


def _host_t(e):
    return e.rec(p("module", str_(e)), p("name", str_(e)))


def module(e):
    lo = lambda *path: e.lower(e.fld(e.v(path[0]), *path[1:]))  # noqa: E731
    x = [
        e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")),
        e.let("meta", e.import_local("meta", meta.FILE)),
        e.let("d", e.define()),
        e.option_type_let(),
    ]
    import_meta = e.rec(
        p("type", e.dstr(IMPORT_META)),
        p(
            "value",
            e.call(
                lo("meta", "map"),
                e.map_new(
                    str_(e),
                    lo("meta", "value_t"),
                    p("module", e.call(lo("meta", "str"), a(e, "module"))),
                    p("name", e.call(lo("meta", "str"), a(e, "name"))),
                ),
            ),
        ),
    )
    tm.fn_def(e, x, "llvm_wasm32", "c_import_t", _import_t(e), ty(e))
    tm.fn_impl(
        e,
        x,
        "c_import_t",
        tm.body(
            e,
            e.ret(
                e.call(
                    lo("llvm", "h_extern_t"),
                    e.rec(
                        # quoted: an import's name may hold characters a bare symbol cannot (`Node.textContent=`)
                        p("name", e.cat(e.s('"'), a(e, "module"), e.s("."), a(e, "name"), e.s('"'))),
                        p("ty", a(e, "ty")),
                        p("libs", e.list_new(str_(e))),
                        p(
                            "attrs",
                            e.cat(
                                e.s(' "wasm-import-module"="'),
                                a(e, "module"),
                                e.s('" "wasm-import-name"="'),
                                a(e, "name"),
                                e.s('"'),
                            ),
                        ),
                        p("meta", e.list_new(lo("llvm", "meta_other_t"), import_meta)),
                    ),
                )
            ),
        ),
    )
    tm.const_factory(
        e,
        x,
        "import_t_b",
        "llvm_wasm32.import_t",
        e.v("c_import_t"),
        ("rec", [("module", "str"), ("name", "str"), ("ty", "type")]),
        result="type",
    )
    tm.fn_def(e, x, "llvm_wasm32", "import_fn", _import_t(e), e.mb.eval_value())
    tm.fn_impl(
        e,
        x,
        "import_fn",
        tm.body(e, e.ret(e.call(e.mb.eval_lower_empty(), e.call(e.lower(e.v("c_import_t")), e.v("arg"))))),
    )
    fn_fields = [
        p("mod", e.fld(e.v("llvm"), "mod_t")),
        p("name", str_(e)),
        p("params", e.list_type(str_(e))),
        p("ty", ty(e)),
        p("body", e.mb.types_expr()),
    ]
    tm.fn_def(e, x, "llvm_wasm32", "export_host_fn", e.rec(*fn_fields), e.mb.eval_value())
    tm.fn_module_throws(e, "export_host_fn")
    tm.fn_impl(
        e,
        x,
        "export_host_fn",
        tm.body(
            e,
            e.let("agg", e.call_m(e.call_m(a(e, "mod"), "m", e.tup()), "abi_aggregates", a(e, "ty"))),
            e.if_only(
                e.not_(e.eq(e.fld(e.v("agg"), "len"), e.int_of(0))),
                tm.module_fail(
                    e,
                    e.call(e.eval_builtin("expr_loc"), a(e, "body")),
                    e.cat(
                        e.s("llvm_wasm32: a host export's parameters and result are scalars; "),
                        a(e, "name"),
                        e.s(" has "),
                        e.join(e.v("agg"), ", "),
                    ),
                ),
            ),
            e.ret(
                e.call(
                    lo("llvm", "export_attrs_fn"),
                    e.rec(
                        *[p(k, a(e, k)) for k, _ in fn_fields],
                        p("attrs", e.cat(e.s('"wasm-export-name"="'), a(e, "name"), e.s('"'))),
                    ),
                )
            ),
        ),
    )
    # `host_imports(meta)`: the imports among a render's metadata (the module made each one's value a map of two
    # strings)
    bad = e.mb.panic(e.s("llvm_wasm32: malformed import metadata"))

    def text(key):
        return e.match_of(e.call_m(e.v("mp"), "get", e.s(key)), "sv", bad, ("str", e.v("sv")))

    tm.fn_def(e, x, "llvm_wasm32", "host_imports", e.list_type(e.fld(e.v("llvm"), "meta_t")), e.list_type(_host_t(e)))
    tm.fn_impl(
        e,
        x,
        "host_imports",
        e.seq(
            e.let("out", e.list_new(e.lower(_host_t(e)))),
            e.foreach(
                e.v("arg"),
                "m0",
                e.match_of(
                    e.call_m0(e.v("m0"), "k"),
                    "mk",
                    e.seq(),
                    (
                        "other",
                        e.if_only(
                            e.eq(e.fld(e.v("mk"), "type"), e.s(IMPORT_META)),
                            e.match_of(
                                e.fld(e.v("mk"), "value"),
                                "mp",
                                bad,
                                (
                                    "map",
                                    tm.push(e, e.v("out"), e.rec(p("module", text("module")), p("name", text("name")))),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(e.v("out")),
        ),
    )
    # the memory intrinsics (llvm.wasm.memory.*.i32: wasm32's memory is addressed by 32-bit offsets)
    isize = e.fld(e.v("llvm"), "isize")
    for name, params in [
        ("memory_size", [e.fld(e.v("llvm"), "i32")]),
        ("memory_grow", [e.fld(e.v("llvm"), "i32"), isize]),
    ]:
        fn_t = e.call(e.fld(e.v("llvm"), "fn"), e.rec(p("params", e.tup(*params)), p("ret", isize)))
        x.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("llvm"), "extern_fn"),
                    e.rec(
                        p("name", e.s("llvm.wasm." + name.replace("_", ".") + ".i32")),
                        p("ty", fn_t),
                        p("libs", e.tup()),
                    ),
                ),
            )
        )
    x.append(e.finish(e.v("d")))
    x.append(
        e.ret(
            e.rec(
                p("import_t", e.fld(e.v("import_t_b"), "func")),
                p("h_import_t", e.v("c_import_t")),
                p("import_fn", e.v("import_fn")),
                p("export_host_fn", e.v("export_host_fn")),
                p("host_imports", e.v("host_imports")),
                p("memory_size", e.v("memory_size")),
                p("memory_grow", e.v("memory_grow")),
            )
        )
    )
    return x
