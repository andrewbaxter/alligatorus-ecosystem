"""orec-test.atz (llvm) / orec-test-wasm.atz (wasi): composites, containers and functions over values that drop
(destructor.atz blocks over `ptr(void)`, a record `{a: block, n: i32}` holding one, a record holding two, a union
over the record, a declared record, a vec and an option of records, an owned type over the record), each step
bound in a sequence of its own and checked against the destroy count it must leave: the exit status is 0, else the
number of the first step whose count was wrong (100 + the number for a count checked inside the step). The steps:

- records: a bound record drops its field; the field read as a borrow; assigned (the old block drops at once);
  bound out of the record (moved); the record bound to another, passed by value, read from a temporary;
- the owned type over the record (`orec`): the same, plus `move()`, the field assigned, the value passed to an owned
  parameter; an owned type over a record with no owned field bound to another (nothing drops);
- owned bindings: bound to another, passed to an owned parameter;
- partial moves: a field moved out in both branches, revived by assignment, moved out of a parameter in the callee;
  the whole record assigned; a record with two owned fields bound and passed;
- unions: matched with the payload moved into the case, assigned, passed, matched with the payload left alone, a
  temporary matched, a union over the block itself matched (with and without arm values);
- a declared record (`record_declare`/`record_impl`), a vec, an option and a union holding a record;
- an owned vec of records (values.atz's element aspect): the element read in place (a field, a borrow of the owned
  field), assigned (the old element drops at once), the owned field bound out of it (moved), popped (the option owns
  it), the first of two removed (the second shifts, nothing drops twice);
- returns: a function returning its own owned local (moved out by the return), one returning a record with an owned
  field;
- lifetime functions (lifetimes.atz's `input`/`output`/`call_of`): a result held while its owner lives, results as
  temporaries, a nested call's result returned, a result over two inputs.

ERR_<step> (llvm) builds one step that must fail to compile: an owned binding used after its move (`ouse`); a field
moved out twice (`pm2`) or the record used whole after it (`pmw`); a field moved out in one branch only (`br1`); a
union used whole after a case moved its payload out (`umuse`); a vec element bound in place (`vbind`); lifetime
functions: two mutable results of one owner at once (`lftwo`), the owner reassigned while a result lives (`lfset`), a
local's borrow returned (`lfbad`), a nested call's result held while the owner is used again (`lfnest2`), one of two
inputs reassigned while the result lives (`lftwoin2`), a shared input as a mutable result (`lfrefmut`), a call over
a call's result held while the owner is used again (`lfchain`: the inner result's loans carry over).
"""

from .. import target_mb as tm
from ..apps import lifetime_func_deps, typed_func_dep, wasi_proc_exit
from ..root_mode import APP, IR, root_mode_finish
from ..wasm.wat import bind_types

LLVM = "llvm"
WASM = "wasm"
FILES = {LLVM: "orec-test.atz", WASM: "orec-test-wasm.atz"}
ERR_STEPS = [
    "ouse",
    "pm2",
    "pmw",
    "br1",
    "umuse",
    "vbind",
    "lftwo",
    "lfset",
    "lfbad",
    "lfnest2",
    "lftwoin2",
    "lfrefmut",
    "lfchain",
]
# the run's steps in order, each with the destroys it adds
RUN_STEPS = [
    ("s1", 1),
    ("s2", 1),
    ("s3", 2),
    ("bind", 1),
    ("mv", 1),
    ("pass", 1),
    ("tmp", 1),
    ("own", 1),
    ("own_ref", 1),
    ("own_bind", 1),
    ("own_mv", 1),
    ("own_pass", 1),
    ("oprec_mv", 0),
    ("own_move", 1),
    ("own_set", 2),
    ("omv", 1),
    ("opass", 1),
    ("br2", 1),
    ("revive", 2),
    ("param", 1),
    ("setw", 2),
    ("two_mv", 2),
    ("two_pass", 2),
    ("um", 1),
    ("uset", 2),
    ("upass", 1),
    ("uleft", 1),
    ("utmp", 1),
    ("ubm", 1),
    ("ubv", 1),
    ("decl", 1),
    ("vec", 1),
    ("opt", 1),
    ("oloop", 1),
    ("union", 1),
    ("vown", 1),
    ("vat", 1),
    ("vref", 1),
    ("vset", 2),
    ("vmv", 1),
    ("vpop", 1),
    ("vrm", 2),
    ("retb", 1),
    ("retr", 1),
    ("lfok", 1),
    ("lftmp", 1),
    ("lfnest", 1),
    ("lftwoin", 2),
]


def _lo(e, name):
    return e.lower(e.v(name))


def err_mode(step):
    return "err_" + step


def module(e, kind, mode=APP):
    wasm = kind == WASM
    err = mode[4:] if mode.startswith("err_") else None
    top = []
    if wasm:
        top.append(e.let("wasm", e.import_local("wasm", "wat-2.0.atz")))
        top.append(e.let("wasi", e.import_local("wasi", "wasi-0.1.atz")))
        top.append(e.let("m", e.call(e.fld(e.v("wasm"), "new"), e.tup())))
        top.append(e.let("heap", e.import_local("wasm_alloc", "wasm-alloc.atz")))
        lib = e.v("wasm")
        bind_types(e, top)
        top.append(e.let("proc_exit_fn_t", e.fld(e.v("wasi"), "proc_exit_t")))
    else:
        top.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
        top.append(e.let("ll", e.call(e.fld(e.v("llvm"), "new"), e.tup())))
        top.append(e.let("c", e.import_local("libc", "libc-2.42.atz")))
        lib = e.v("llvm")
        for t in ["i32", "void"]:
            top.append(e.let("t_" + t, e.fld(lib, t)))
        top.append(e.let("t_pv", e.call(e.fld(lib, "ptr"), e.v("t_void"))))
    top.append(e.let("t_pi32", e.call(e.fld(lib, "ptr"), e.v("t_i32"))))
    top.append(e.let("ptr_cast", e.fld(lib, "ptr_cast")))
    top.append(e.let("main_fn_t", e.call(e.fld(lib, "fn"), e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32"))))))
    top.append(
        e.let(
            "destroy_fn_t",
            e.call(e.fld(lib, "fn"), e.rec(e.p("params", e.tup(e.v("t_pv"))), e.p("ret", e.v("t_void")))),
        )
    )
    top.append(
        e.let(
            "count",
            e.call(
                e.fld(lib, "alloc_dep"),
                e.rec(e.p("name", e.s("destroy_count")), e.p("size", e.n(4)) if wasm else e.p("ty", e.v("t_i32"))),
            ),
        )
    )

    def cell():
        return tm.ptr_at(e, tm.conv(e, _lo(e, "ptr_cast"), e.call(_lo(e, "count"), e.tup()), _lo(e, "t_pi32")), e.n(0))

    def fn_dep(name, params, param_types, ret, body_):
        return typed_func_dep(e, lib, name, params, param_types, ret, body_)

    top.append(fn_dep("destroy", ["p"], ["t_pv"], "t_void", e.mb.set(cell(), e.mb.operator_add(cell(), e.n(1)))))
    top.append(e.let("destructor", e.import_local("destructor", "destructor.atz")))
    top.append(
        e.let(
            "blk",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(e.p("under", e.v("t_pv")), e.p("destroy", e.stage(e.call(e.lower(e.v("destroy")), e.v("self"))))),
            ),
        )
    )
    for f in ["type", "own", "ref", "mut"]:
        top.append(e.let("blk_" + f, e.fld(e.v("blk"), f)))
    fields = e.rec(e.p("a", e.v("blk_type")), e.p("n", e.v("t_i32")))
    top.append(e.let("rec_t", e.call(e.fld(lib, "record"), fields)))
    top.append(
        e.let(
            "rec2_t",
            e.call(
                e.fld(lib, "record"),
                e.rec(e.p("a", e.v("blk_type")), e.p("b", e.v("blk_type")), e.p("n", e.v("t_i32"))),
            ),
        )
    )
    top.append(e.let("decl_t", e.call(e.fld(lib, "record_declare"), e.s("orec_row"))))
    top.append(e.call(e.fld(lib, "record_impl"), e.rec(e.p("rec", e.v("decl_t")), e.p("fields", fields))))
    top.append(e.let("vec", e.import_local("vec", "vec-wasm.atz" if wasm else "vec-llvm.atz")))
    top.append(e.let("rows", e.call(e.fld(e.v("vec"), "type"), e.v("rec_t"))))
    top.append(e.let("rows_new", e.fld(e.v("rows"), "new")))
    top.append(e.let("rows_own", e.fld(e.v("rows"), "own")))
    top.append(e.let("option", e.import_local("option", "option-wasm.atz" if wasm else "option-llvm.atz")))
    top.append(e.let("orow", e.call(e.fld(e.v("option"), "type"), e.v("rec_t"))))
    top.append(e.let("orow_some", e.fld(e.v("orow"), "some")))
    top.append(e.let("orow_none", e.fld(e.v("orow"), "none")))
    top.append(e.let("union", e.import_local("union", "union-wasm.atz" if wasm else "union-llvm.atz")))
    top.append(e.let("ud", e.call(e.fld(e.v("union"), "declare"), e.tup(e.s("row"), e.s("none")))))
    top.append(
        e.let(
            "ui",
            e.call(
                e.fld(e.v("union"), "impl"),
                e.rec(
                    e.p("union", e.fld(e.v("ud"), "raw")),
                    e.p("payloads", e.rec(e.p("row", e.v("rec_t")), e.p("none", e.v("t_i32")))),
                ),
            ),
        )
    )
    top.append(e.let("u_row", e.call(e.fld(e.fld(e.v("ui"), "make"), "get"), e.s("row"))))
    top.append(e.let("u_t", e.fld(e.v("ui"), "type")))
    top.append(e.let("ud2", e.call(e.fld(e.v("union"), "declare"), e.tup(e.s("b"), e.s("n")))))
    top.append(
        e.let(
            "ui2",
            e.call(
                e.fld(e.v("union"), "impl"),
                e.rec(
                    e.p("union", e.fld(e.v("ud2"), "raw")),
                    e.p("payloads", e.rec(e.p("b", e.v("blk_type")), e.p("n", e.fld(lib, "unit")))),
                ),
            ),
        )
    )
    top.append(e.let("u_b", e.call(e.fld(e.fld(e.v("ui2"), "make"), "get"), e.s("b"))))
    top.append(fn_dep("usink", ["q"], ["u_t"], "t_void", e.seq()))
    top.append(fn_dep("sink", ["q"], ["rec_t"], "t_void", e.seq()))
    top.append(fn_dep("take_a", ["q"], ["rec_t"], "t_void", e.seq(e.let("qa", e.fld(e.v("q"), "a")))))
    top.append(fn_dep("bsink", ["q"], ["blk_type"], "t_void", e.seq()))
    top.append(
        e.let(
            "orec",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(e.p("under", e.v("rec_t")), e.p("destroy", e.stage(e.call(e.lower(e.v("sink")), e.v("self"))))),
            ),
        )
    )
    for f in ["type", "own", "ref", "mut"]:
        top.append(e.let("orec_" + f, e.fld(e.v("orec"), f)))
    top.append(fn_dep("sink2", ["q"], ["rec2_t"], "t_void", e.seq()))
    top.append(e.let("prec_t", e.call(e.fld(lib, "record"), e.rec(e.p("n", e.v("t_i32"))))))
    top.append(fn_dep("sink3", ["q"], ["prec_t"], "t_void", e.seq()))
    top.append(
        e.let(
            "oprec",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(e.p("under", e.v("prec_t")), e.p("destroy", e.stage(e.call(e.lower(e.v("sink3")), e.v("self"))))),
            ),
        )
    )
    for f in ["type", "own"]:
        top.append(e.let("oprec_" + f, e.fld(e.v("oprec"), f)))
    top.append(fn_dep("osink", ["q"], ["orec_type"], "t_void", e.seq()))

    def block():
        heap = e.fld(_lo(e, "heap"), "malloc") if wasm else e.fld(_lo(e, "c"), "malloc")
        return e.mb.as_(e.call(heap, e.n(16)), _lo(e, "blk_own"))

    def row(ty="rec_t"):
        return e.mb.as_(e.rec(e.p("a", block()), e.p("n", e.mb.as_(e.n(1), _lo(e, "t_i32")))), _lo(e, ty))

    def row2():
        return e.mb.as_(
            e.rec(e.p("a", block()), e.p("n", e.mb.as_(e.n(1), _lo(e, "t_i32"))), e.p("b", block())), _lo(e, "rec2_t")
        )

    # a function returning its own owned local: the return moves it out (`mkb`); one returning a record (`mkr`)
    top.append(fn_dep("mkb", [], [], "blk_type", e.seq(e.let("b", block()), e.ret(e.v("b")))))
    top.append(fn_dep("mkr", [], [], "rec_t", e.seq(e.let("r", row()), e.ret(e.v("r")))))
    # lifetime functions (lifetimes.atz)
    top.append(e.let("lt", e.import_local("lifetimes", "lifetimes.atz")))

    def lfunc(name, params, types, ret, body_):
        """A lifetime function `name`: each borrow parameter an input at its own level, the result the output."""
        top.extend(lifetime_func_deps(e, lib, e.v("lt"), name, params, types, ret, body_))

    # `idf(b: mut blk) -> mut blk` returns its parameter; `nestf` returns a call's result over its parameter (Rust's
    # `fn nestf<'a>(b: &'a mut B) -> &'a mut B { idf(b) }`); `twof` returns either of two inputs
    lfunc("idf", ["b"], ["blk_mut"], "blk_mut", e.seq(e.ret(e.v("b"))))
    lfunc("nestf", ["b"], ["blk_mut"], "blk_mut", e.seq(e.ret(e.call(_lo(e, "idf"), e.v("b")))))
    lfunc(
        "twof",
        ["b", "c"],
        ["blk_mut", "blk_mut"],
        "blk_mut",
        e.seq(e.ret(e.if_else(e.eq(cell(), e.n(0)), e.v("b"), e.v("c")))),
    )
    if err == "lfbad":
        # a local's borrow returned
        lfunc(
            "badf",
            ["b"],
            ["blk_mut"],
            "blk_mut",
            e.seq(e.let("y", block()), e.ret(e.mb.as_(e.v("y"), _lo(e, "blk_mut")))),
        )
    if err == "lfrefmut":
        # a shared input as a mutable result
        lfunc("rmf", ["b"], ["blk_ref"], "blk_mut", e.seq(e.ret(e.v("b"))))

    def ovec():
        return e.let("v", e.mb.as_(e.call(_lo(e, "rows_new"), e.tup()), _lo(e, "rows_own")))

    def push():
        return e.call(e.fld(e.v("v"), "push"), row())

    def at0():
        return e.call(e.fld(e.v("v"), "at"), e.mb.as_(e.n(0), _lo(e, "t_i32")))

    def i32(n):
        return e.mb.as_(e.n(n), _lo(e, "t_i32"))

    def fail(code):
        return e.if_only(e.eq(e.v("fails"), i32(0)), e.mb.set(e.v("fails"), i32(code)))

    def call(name, *args):
        return e.call(_lo(e, name), args[0] if len(args) == 1 else e.tup(*args))

    def match_row(u, arm):
        return e.match_of(u, "it", None, e.p("row", arm), e.p("none", e.seq()))

    def steps(base, number):
        """The steps: `base` the destroy count before the step, `number` its number (for a count checked inside)."""

        def mid(k):
            return e.if_only(e.not_(e.eq(cell(), e.n(base + k))), fail(100 + number))

        return {
            "s1": e.seq(e.let("r", row())),
            "s2": e.seq(e.let("r", row()), e.let("b", e.mb.as_(e.fld(e.v("r"), "a"), _lo(e, "blk_ref")))),
            "s3": e.seq(e.let("r", row()), e.mb.set(e.fld(e.v("r"), "a"), block()), mid(1)),
            "bind": e.seq(e.let("r", row()), e.let("b", e.fld(e.v("r"), "a"))),
            "mv": e.seq(e.let("r", row()), e.let("r2", e.v("r"))),
            "pass": e.seq(e.let("r", row()), call("sink", e.v("r"))),
            "tmp": e.seq(e.let("n", e.fld(row(), "n"))),
            "own": e.seq(e.let("r", row("orec_own"))),
            "own_ref": e.seq(
                e.let("r", row("orec_own")), e.let("b", e.mb.as_(e.fld(e.v("r"), "a"), _lo(e, "blk_ref")))
            ),
            "own_bind": e.seq(e.let("r", row("orec_own")), e.let("b", e.fld(e.v("r"), "a"))),
            "own_mv": e.seq(e.let("r", row("orec_own")), e.let("r2", e.v("r"))),
            "own_pass": e.seq(e.let("r", row("orec_own")), call("osink", e.v("r"))),
            "oprec_mv": e.seq(
                e.let("r", e.mb.as_(e.rec(e.p("n", i32(1))), _lo(e, "oprec_own"))), e.let("r2", e.v("r"))
            ),
            "own_move": e.seq(e.let("r", row("orec_own")), e.let("r2", e.call(e.fld(e.v("r"), "move"), e.tup()))),
            "own_set": e.seq(e.let("r", row("orec_own")), e.mb.set(e.fld(e.v("r"), "a"), block()), mid(1)),
            "omv": e.seq(e.let("b", block()), e.let("b2", e.v("b"))),
            "opass": e.seq(e.let("b", block()), call("bsink", e.v("b"))),
            "ouse": e.seq(e.let("b", block()), e.let("b2", e.v("b")), e.let("b3", e.v("b"))),
            "pm2": e.seq(e.let("r", row()), e.let("b", e.fld(e.v("r"), "a")), e.let("c", e.fld(e.v("r"), "a"))),
            "pmw": e.seq(e.let("r", row()), e.let("b", e.fld(e.v("r"), "a")), call("sink", e.v("r"))),
            "br1": e.seq(
                e.let("r", row()),
                e.if_only(e.eq(cell(), e.n(base)), e.seq(e.let("b", e.fld(e.v("r"), "a")))),
            ),
            "br2": e.seq(
                e.let("r", row()),
                e.if_else(
                    e.eq(cell(), e.n(base)),
                    e.seq(e.let("b", e.fld(e.v("r"), "a"))),
                    e.seq(e.let("c", e.fld(e.v("r"), "a"))),
                ),
            ),
            "revive": e.seq(
                e.let("r", row()), e.let("b", e.fld(e.v("r"), "a")), e.mb.set(e.fld(e.v("r"), "a"), block())
            ),
            "param": e.seq(call("take_a", row())),
            "setw": e.seq(e.let("r", row()), e.mb.set(e.v("r"), row()), mid(1)),
            "two_mv": e.seq(e.let("r", row2()), e.let("r2", e.v("r"))),
            "two_pass": e.seq(e.let("r", row2()), call("sink2", e.v("r"))),
            "um": e.seq(e.let("u", call("u_row", row())), match_row(e.v("u"), e.seq(e.let("rr", e.v("it"))))),
            "uset": e.seq(e.let("u", call("u_row", row())), e.mb.set(e.v("u"), call("u_row", row())), mid(1)),
            "upass": e.seq(e.let("u", call("u_row", row())), call("usink", e.v("u"))),
            "uleft": e.seq(e.let("u", call("u_row", row())), match_row(e.v("u"), e.seq())),
            "utmp": e.seq(match_row(call("u_row", row()), e.seq(e.let("rr", e.v("it"))))),
            "umuse": e.seq(
                e.let("u", call("u_row", row())),
                match_row(e.v("u"), e.seq(e.let("rr", e.v("it")))),
                call("usink", e.v("u")),
            ),
            "ubm": e.seq(
                e.let("u", call("u_b", block())),
                e.match_of(e.v("u"), "it", None, e.p("b", e.seq(e.let("rr", e.v("it")))), e.p("n", e.seq())),
            ),
            "ubv": e.seq(
                e.let("u", call("u_b", block())),
                e.let("t", e.match_of(e.v("u"), "it", None, e.p("b", i32(1)), e.p("n", i32(0)))),
            ),
            "decl": e.seq(e.let("r", row("decl_t"))),
            "vec": e.seq(e.let("v", call("rows_new")), push()),
            "opt": e.seq(e.let("o", call("orow_some", row()))),
            # assigned in a loop (left at its top, before the assignment): the value the later round wrote is the
            # one read after the loop, destroyed once
            "oloop": e.seq(
                e.let("o", call("orow_none", e.tup())),
                e.let("k", i32(0)),
                e.mb.labeled(
                    "ol",
                    e.mb.loop(
                        e.seq(
                            e.if_only(e.eq(e.v("k"), i32(1)), e.mb.return_label("ol")),
                            e.mb.set(e.v("k"), i32(1)),
                            e.mb.set(e.v("o"), call("orow_some", row())),
                        )
                    ),
                ),
                e.match_of(
                    e.v("o"), "it", None, e.p("some", e.seq(e.let("rr", e.v("it")))), e.p("none", fail(100 + number))
                ),
            ),
            "union": e.seq(e.let("u", call("u_row", row()))),
            "vown": e.seq(ovec(), push()),
            "vat": e.seq(ovec(), push(), e.let("k", e.fld(at0(), "n"))),
            "vref": e.seq(ovec(), push(), e.let("b", e.mb.as_(e.fld(at0(), "a"), _lo(e, "blk_ref")))),
            "vset": e.seq(ovec(), push(), e.mb.set(at0(), row()), mid(1)),
            "vbind": e.seq(ovec(), push(), e.let("r", at0())),
            "vmv": e.seq(ovec(), push(), e.let("b", e.fld(at0(), "a"))),
            "vpop": e.seq(ovec(), push(), e.let("o", e.call(e.fld(e.v("v"), "pop"), e.tup()))),
            "vrm": e.seq(ovec(), push(), push(), e.let("r", e.call(e.fld(e.v("v"), "remove"), i32(0))), mid(0)),
            "retb": e.seq(e.let("r", call("mkb"))),
            "retr": e.seq(e.let("r", call("mkr"))),
            "lfok": e.seq(
                e.let("x", block()),
                e.let("r", call("idf", e.v("x"))),
                e.let("p", e.mb.as_(e.v("r"), _lo(e, "blk_ref"))),
            ),
            "lftwo": e.seq(e.let("x", block()), e.let("r", call("idf", e.v("x"))), e.let("r2", call("idf", e.v("x")))),
            "lfset": e.seq(
                e.let("x", block()),
                e.let("r", call("idf", e.v("x"))),
                e.mb.set(e.v("x"), block()),
                e.let("p", e.mb.as_(e.v("r"), _lo(e, "blk_ref"))),
            ),
            "lftmp": e.seq(e.let("x", block()), call("idf", e.v("x")), call("idf", e.v("x"))),
            "lfnest": e.seq(
                e.let("x", block()),
                e.let("r", call("nestf", e.v("x"))),
                e.let("p", e.mb.as_(e.v("r"), _lo(e, "blk_ref"))),
            ),
            "lfnest2": e.seq(
                e.let("x", block()), e.let("r", call("nestf", e.v("x"))), e.let("r2", call("idf", e.v("x")))
            ),
            "lfchain": e.seq(
                e.let("x", block()),
                e.let("r", call("idf", call("idf", e.v("x")))),
                e.let("r2", call("idf", e.v("x"))),
            ),
            "lftwoin": e.seq(
                e.let("x", block()),
                e.let("y", block()),
                e.let("r", call("twof", e.v("x"), e.v("y"))),
                e.let("p", e.mb.as_(e.v("r"), _lo(e, "blk_ref"))),
            ),
            "lftwoin2": e.seq(
                e.let("x", block()),
                e.let("y", block()),
                e.let("r", call("twof", e.v("x"), e.v("y"))),
                e.mb.set(e.v("y"), block()),
                e.let("p", e.mb.as_(e.v("r"), _lo(e, "blk_ref"))),
            ),
            "lfrefmut": e.seq(e.let("x", block()), e.let("r", call("rmf", e.v("x")))),
            "lfbad": e.seq(e.let("x", block()), e.let("r", call("badf", e.v("x")))),
        }

    stmts = [e.let("fails", i32(0))]
    if err is not None:
        stmts.append(steps(0, 1)[err])
    else:
        total = 0
        for number, (name, delta) in enumerate(RUN_STEPS, 1):
            stmts.append(steps(total, number)[name])
            total += delta
            stmts.append(e.if_only(e.not_(e.eq(cell(), e.n(total))), fail(number)))
    if wasm:
        wasi_proc_exit(e, top)
        top.append(
            e.let("start_fn_t", e.call(e.fld(lib, "fn"), e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_void")))))
        )
        status = e.call(e.fld(e.v("fails"), "wrap"), _lo(e, "t_u32"))
        top.append(
            e.let(
                "start",
                e.call(
                    e.fld(lib, "export_fn"),
                    e.rec(
                        e.p("mod", e.v("m")),
                        e.p("name", e.s("_start")),
                        e.p("params", e.tup()),
                        e.p("ty", e.v("start_fn_t")),
                        e.p("body", e.stage(e.seq(*stmts, e.call(_lo(e, "proc_exit"), status)))),
                    ),
                ),
            )
        )
        top.append(e.ret(e.call(e.fld(e.v("wasm"), "build"), e.call_m0(e.v("m"), "render"))))
        return top
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("llvm"), "export_fn"),
                e.rec(
                    e.p("mod", e.v("ll")),
                    e.p("name", e.s("main")),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("main_fn_t")),
                    e.p("body", e.stage(e.seq(*stmts, e.ret(e.v("fails"))))),
                ),
            ),
        )
    )
    top.append(root_mode_finish(IR if err is not None else mode, e, e.v("llvm"), e.v("ll")))
    return top
