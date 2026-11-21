"""orec-test.atz (an llvm app): composites, containers and functions over values that drop
(destructor.atz blocks over `ptr(void)`, a record `{a: block, n: i32}` holding one, a record holding two, a union
over the record, a declared record, a vec and an option of records, an owned type over the record), each step
bound in a sequence of its own and checked against the destroy count it must leave: the exit status is 0, else the
number of the first step whose count was wrong (100 + the number for a count checked inside the step). The steps:

- records: a bound record drops its field; the field read as a borrow; assigned (the old block drops at once);
  bound out of the record (moved); the record bound to another, passed by value, read from a temporary;
- the owned type over the record (`orec`): the same, plus `move()`, the field assigned, the value passed to an owned
  parameter; an owned type over a record with no owned field bound to another (nothing drops);
- owned bindings: bound to another, passed to an owned parameter; an owned block borrowed whole twice; an owned
  record borrowed whole, read through the borrow (a field, a field borrowed, a field bound: a borrow), the record
  read after, passed to a function taking its borrow (a field read, a field borrowed there) directly and as a
  bound borrow, and read after; an owned record borrowed whole mutably, a field read and assigned through the
  borrow (the old block drops at once), the whole record assigned through it (the old record drops at once); an
  owned vec borrowed whole;
- partial moves: a field moved out in both branches, revived by assignment, moved out of a parameter in the callee;
  the whole record assigned; a record with two owned fields bound and passed;
- unions: matched with the payload moved into the case, assigned, passed, matched with the payload left alone, a
  temporary matched, a union over the block itself matched (with and without arm values); a union holding a record
  borrowed whole and matched through the borrow (the payload a derived reference: a field read, a field borrowed);
  a union holding that union borrowed whole, matched and the payload matched again (as it is, cast to the inner
  union's borrow), the union used after; an element of a vec of unions borrowed shared and matched through the borrow,
  directly and through a whole borrow of the vec (the mutable element place borrowed shared);
- unions matched in place (Rust's `match &v[i] { V(h) => .. }`): a vec element matched as it is, the record payload
  bound as a borrow of the element at the place's access (mutable through the owned vec: a field assigned, the owned
  field replaced, read back after; shared through a shared borrow of the vec; mutable through a mutable one), the vec
  pushed to after the case; a record's union field matched through a borrow of the record and through a vec element;
- a declared record (`record_declare`/`record_impl`), a vec, an option and a union holding a record;
- an owned vec of records (values.atz's element aspect): the element read in place (a field, a borrow of the owned
  field), assigned (the old element drops at once), the owned field bound out of it (moved), popped (the option owns
  it), the first of two removed (the second shifts, nothing drops twice);
- returns: a function returning its own owned local (moved out by the return), one returning a record with an owned
  field;
- lifetime functions (lifetimes.atz's `input`/`output`/`call_of`): a result held while its owner lives, results as
  temporaries, a nested call's result returned, a result over two inputs.

ERR_<step> builds one step that must fail to compile: an owned binding used after its move (`ouse`); a field
moved out twice (`pm2`) or the record used whole after it (`pmw`); a field moved out in one branch only (`br1`); an
owned option field moved out with `move()` twice (`fmv2`), in one branch only (`fmvbr1`) or the record used whole
after it (`fmvw`); a union used whole after a case moved its payload out (`umuse`); a field taken as owned (moved
out) through a whole borrow of the record (`bwmv`) or through a borrowed record parameter (`bpmv`); a union's record
payload taken whole (`ubwmv`) or its owned field taken (`ubfmv`) through a whole borrow of the union; a temporary
owned record passed directly to a parameter taking its borrow (`ptmp`: a borrow needs a binding); a vec element
bound in place (`vbind`); lifetime functions: two mutable results of one owner at once (`lftwo`), the owner
reassigned while a result lives (`lfset`), a local's borrow returned (`lfbad`), a nested call's result held while
the owner is used again (`lfnest2`), one of two inputs reassigned while the result lives (`lftwoin2`), a shared
input as a mutable result (`lfrefmut`), a call over a call's result held while the owner is used again (`lfchain`:
the inner result's loans carry over); while a case's payload borrow of a vec element lives: the payload taken whole
(`upmv`) or its owned field taken (`upfmv`), the vec pushed to (`uppush`), the element removed (`uprm`), the vec
moved away (`upout`); a payload reached through a shared borrow of the vec assigned (`upshset`).

A plain record has no module-level borrow type (lifetimes.atz's `ref`/`mut` are host functions; a destructor type
computes its `ref` for it), so a whole borrow of a plain record with an owned field arises only through parameters and
element views (`own_pref`, the vec steps), not through `as`.
"""

from .. import target_mb as tm
from ..llvm.app import lifetime_func_deps, typed_func_dep
from ..root_mode import APP, IR, platform_let, root_mode_finish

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
    "fmv2",
    "fmvbr1",
    "fmvw",
    "bwmv",
    "bpmv",
    "ptmp",
    "ubwmv",
    "ubfmv",
    "upmv",
    "upfmv",
    "uppush",
    "uprm",
    "upout",
    "upshset",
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
    ("blk_wref", 1),
    ("own_wref", 1),
    ("own_pref", 1),
    ("own_prefb", 1),
    ("own_wmut", 2),
    ("own_wmset", 2),
    ("vwref", 1),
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
    ("uwref", 1),
    ("uwmut", 1),
    ("uwmut_own", 2),
    ("vuref", 1),
    ("vuwref", 1),
    ("upmut", 2),
    ("upref", 1),
    ("upwmut", 1),
    ("upafter", 2),
    ("uprf", 1),
    ("upvrf", 1),
    ("uuwref", 1),
    ("uuwref_as", 1),
    ("decl", 1),
    ("vec", 1),
    ("opt", 1),
    ("union", 1),
    ("ubound", 1),
    ("obound", 1),
    ("vbound", 1),
    ("ropt", 1),
    ("ropt_mv", 1),
    ("ropt_pass", 1),
    ("ropt_tu", 1),
    ("ropt_wref", 1),
    ("ropt_u", 1),
    ("ropt_fmv", 1),
    ("ropt_fmvb", 1),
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


def module(e, mode=APP):
    err = mode[4:] if mode.startswith("err_") else None
    top = []
    top.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
    top.append(e.let("ll", e.call(e.fld(e.v("llvm"), "new"), e.tup())))
    top.append(e.let("c", e.import_local("libc", "libc-hosted.atz")))
    lib = e.v("llvm")
    for t in ["i32", "usize", "void"]:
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
                e.rec(e.p("name", e.s("destroy_count")), e.p("ty", e.v("t_i32"))),
            ),
        )
    )

    def cell():
        return tm.ptr_at(e, tm.conv(e, _lo(e, "ptr_cast"), e.call(_lo(e, "count"), e.tup()), _lo(e, "t_pi32")), e.n(0))

    def fn_dep(name, params, param_types, ret, body_):
        return typed_func_dep(e, lib, name, params, param_types, ret, body_)

    # a block's destroy counts and frees it
    top.append(
        fn_dep(
            "destroy",
            ["p"],
            ["t_pv"],
            "t_void",
            e.seq(
                e.mb.set(cell(), e.mb.operator_add(cell(), e.n(1))),
                e.call(e.fld(_lo(e, "c"), "free"), e.v("p")),
            ),
        )
    )
    top.append(e.let("destructor", e.import_local("destructor", "destructor-sys.atz")))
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
    top.append(e.let("vec", e.import_local("vec", "vec-llvm.atz")))
    top.append(e.let("rows", e.call(e.fld(e.v("vec"), "type"), e.v("rec_t"))))
    top.append(e.let("rows_new", e.fld(e.v("rows"), "new")))
    top.append(e.let("rows_ref", e.fld(e.v("rows"), "ref")))
    top.append(e.let("option", e.import_local("option", "option-llvm.atz")))
    top.append(e.let("orow", e.call(e.fld(e.v("option"), "type"), e.v("rec_t"))))
    top.append(e.let("orow_some", e.fld(e.v("orow"), "some")))
    top.append(e.let("union", e.import_local("union", "union-llvm.atz")))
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
    # the union's whole borrow (lifetimes.atz's `ref` over it: it reads as its tuple) and a vec of unions
    top.append(e.let("u_ref", e.fld(e.v("ui"), "ref")))
    top.append(e.let("u_mut", e.fld(e.v("ui"), "mut")))
    top.append(e.let("urows", e.call(e.fld(e.v("vec"), "type"), e.v("u_t"))))
    top.append(e.let("urows_new", e.fld(e.v("urows"), "new")))
    top.append(e.let("urows_ref", e.fld(e.v("urows"), "ref")))
    top.append(e.let("urows_mut", e.fld(e.v("urows"), "mut")))
    top.append(e.let("urows_t", e.fld(e.v("urows"), "type")))
    # a record holding the union (its field matched in place) and a vec of such records
    top.append(e.let("urec_t", e.call(e.fld(lib, "record"), e.rec(e.p("u", e.v("u_t")), e.p("n", e.v("t_i32"))))))
    top.append(e.let("urecs", e.call(e.fld(e.v("vec"), "type"), e.v("urec_t"))))
    top.append(e.let("urecs_new", e.fld(e.v("urecs"), "new")))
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
    # a union holding the union over the record (nested owned unions), and its whole borrow
    top.append(e.let("ud4", e.call(e.fld(e.v("union"), "declare"), e.tup(e.s("u"), e.s("none")))))
    top.append(
        e.let(
            "ui4",
            e.call(
                e.fld(e.v("union"), "impl"),
                e.rec(
                    e.p("union", e.fld(e.v("ud4"), "raw")),
                    e.p("payloads", e.rec(e.p("u", e.v("u_t")), e.p("none", e.fld(lib, "unit")))),
                ),
            ),
        )
    )
    top.append(e.let("u_u", e.call(e.fld(e.fld(e.v("ui4"), "make"), "get"), e.s("u"))))
    top.append(e.let("uu_ref", e.fld(e.v("ui4"), "ref")))
    # a record holding an option of an owned block, and a union over it
    top.append(e.let("oblk", e.call(e.fld(e.v("option"), "type"), e.v("blk_type"))))
    top.append(e.let("oblk_some", e.fld(e.v("oblk"), "some")))
    top.append(
        e.let(
            "ropt_t",
            e.call(e.fld(lib, "record"), e.rec(e.p("o", e.fld(e.v("oblk"), "type")), e.p("n", e.v("t_i32")))),
        )
    )
    top.append(e.let("ud3", e.call(e.fld(e.v("union"), "declare"), e.tup(e.s("ro"), e.s("none")))))
    top.append(
        e.let(
            "ui3",
            e.call(
                e.fld(e.v("union"), "impl"),
                e.rec(
                    e.p("union", e.fld(e.v("ud3"), "raw")),
                    e.p("payloads", e.rec(e.p("ro", e.v("ropt_t")), e.p("none", e.fld(lib, "unit")))),
                ),
            ),
        )
    )
    top.append(e.let("u_ro", e.call(e.fld(e.fld(e.v("ui3"), "make"), "get"), e.s("ro"))))
    top.append(fn_dep("usink", ["q"], ["u_t"], "t_void", e.seq()))
    top.append(fn_dep("uvsink", ["q"], ["urows_t"], "t_void", e.seq()))
    top.append(fn_dep("sink", ["q"], ["rec_t"], "t_void", e.seq()))
    top.append(fn_dep("rosink", ["q"], ["ropt_t"], "t_void", e.seq()))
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
    top.append(
        fn_dep(
            "osinkr",
            ["q"],
            ["orec_ref"],
            "t_void",
            e.seq(e.let("qn", e.fld(e.v("q"), "n")), e.let("qa", e.mb.as_(e.fld(e.v("q"), "a"), _lo(e, "blk_ref")))),
        )
    )
    if err == "bpmv":
        # a field taken as owned through a borrowed record parameter
        top.append(
            fn_dep(
                "pmv",
                ["q"],
                ["orec_ref"],
                "t_void",
                e.seq(e.let("x", e.mb.as_(e.fld(e.v("q"), "a"), _lo(e, "blk_type")))),
            )
        )

    def block():
        return e.mb.as_(e.call(e.fld(_lo(e, "c"), "malloc"), e.n(16)), _lo(e, "blk_own"))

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
    top.append(e.let("lt", e.import_local("lifetimes", "lifetimes-sys.atz")))
    top.append(e.let("ropt_ref", e.call(e.fld(e.v("lt"), "ref_type"), e.v("ropt_t"))))
    top.append(e.let("urec_ref", e.call(e.fld(e.v("lt"), "ref_type"), e.v("urec_t"))))
    # a borrow type over the plain record holding an owned option field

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
        return e.let("v", e.call(_lo(e, "rows_new"), e.tup()))

    def fmove():
        return e.call(e.fld(e.fld(e.v("r"), "o"), "move"), e.tup())

    def ropt():
        return e.mb.as_(
            e.rec(e.p("o", e.call(_lo(e, "oblk_some"), block())), e.p("n", e.mb.as_(e.n(1), _lo(e, "t_i32")))),
            _lo(e, "ropt_t"),
        )

    def push():
        return e.call(e.fld(e.v("v"), "push"), row())

    def at0():
        return e.call(e.fld(e.v("v"), "at"), e.mb.as_(e.n(0), _lo(e, "t_usize")))

    def uvec():
        return e.let("v", e.call(_lo(e, "urows_new"), e.tup()))

    def upush():
        return e.call(e.fld(e.v("v"), "push"), e.call(_lo(e, "u_row"), row()))

    def uat0(v):
        return e.call(e.fld(v, "at"), e.mb.as_(e.n(0), _lo(e, "t_usize")))

    def i32(n):
        return e.mb.as_(e.n(n), _lo(e, "t_i32"))

    def fail(code):
        return e.if_only(e.eq(e.v("fails"), i32(0)), e.mb.set(e.v("fails"), i32(code)))

    def call(name, *args):
        return e.call(_lo(e, name), args[0] if len(args) == 1 else e.tup(*args))

    def match_row(u, arm):
        return e.match_of(u, "it", None, e.p("row", arm), e.p("none", e.seq()))

    def urec():
        return e.mb.as_(e.rec(e.p("u", e.call(_lo(e, "u_row"), row())), e.p("n", i32(2))), _lo(e, "urec_t"))

    def n_is(v, k, code):
        """Statement: `fail(code)` unless the row payload of the union `v` holds `n == k`."""
        return match_row(v, e.if_only(e.not_(e.eq(e.fld(e.v("it"), "n"), i32(k))), fail(code)))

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
            "own_wref": e.seq(
                e.let("r", row("orec_own")),
                e.let("b", e.mb.as_(e.v("r"), _lo(e, "orec_ref"))),
                e.let("n", e.fld(e.v("b"), "n")),
                e.let("ba", e.mb.as_(e.fld(e.v("b"), "a"), _lo(e, "blk_ref"))),
                e.let("bb", e.fld(e.v("b"), "a")),
                e.let("n2", e.fld(e.v("r"), "n")),
            ),
            "own_pref": e.seq(e.let("r", row("orec_own")), call("osinkr", e.v("r")), e.let("n2", e.fld(e.v("r"), "n"))),
            "own_prefb": e.seq(
                e.let("r", row("orec_own")),
                e.let("b", e.mb.as_(e.v("r"), _lo(e, "orec_ref"))),
                call("osinkr", e.v("b")),
                e.let("n2", e.fld(e.v("r"), "n")),
            ),
            # a mutable whole borrow: a field read and assigned through it (the old block drops at once), a field
            # borrowed through it, the record read after
            "own_wmut": e.seq(
                e.let("r", row("orec_own")),
                e.seq(
                    e.let("b", e.mb.as_(e.v("r"), _lo(e, "orec_mut"))),
                    e.let("n", e.fld(e.v("b"), "n")),
                    e.mb.set(e.fld(e.v("b"), "a"), block()),
                    mid(1),
                    e.let("ba", e.mb.as_(e.fld(e.v("b"), "a"), _lo(e, "blk_ref"))),
                ),
                e.let("n2", e.fld(e.v("r"), "n")),
            ),
            # the whole record assigned through a mutable whole borrow (the old record drops at once)
            "own_wmset": e.seq(
                e.let("r", row("orec_own")),
                e.seq(
                    e.let("b", e.mb.as_(e.v("r"), _lo(e, "orec_mut"))),
                    e.mb.set(e.v("b"), row("orec_own")),
                    mid(1),
                ),
                e.let("n2", e.fld(e.v("r"), "n")),
            ),
            # a temporary owned record passed directly to a parameter taking its borrow: refused (a borrow needs a
            # binding, or the owner moves into an owned parameter)
            "ptmp": e.seq(call("osinkr", row("orec_own"))),
            "bpmv": e.seq(e.let("r", row("orec_own")), call("pmv", e.v("r"))),
            "bwmv": e.seq(
                e.let("r", row("orec_own")),
                e.let("b", e.mb.as_(e.v("r"), _lo(e, "orec_ref"))),
                e.let("x", e.mb.as_(e.fld(e.v("b"), "a"), _lo(e, "blk_type"))),
            ),
            "vwref": e.seq(ovec(), push(), e.let("b", e.mb.as_(e.v("v"), _lo(e, "rows_ref")))),
            "blk_wref": e.seq(
                e.let("x", block()),
                e.let("p", e.mb.as_(e.v("x"), _lo(e, "blk_ref"))),
                e.let("p2", e.mb.as_(e.v("x"), _lo(e, "blk_ref"))),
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
            # a union holding a record borrowed whole, matched through the borrow: the payload is a reference derived
            # from it (a field read, a field borrowed), the union read after
            "uwref": e.seq(
                e.let("u", call("u_row", row())),
                e.seq(
                    e.let("b", e.mb.as_(e.v("u"), _lo(e, "u_ref"))),
                    match_row(
                        e.v("b"),
                        e.seq(
                            e.let("n", e.fld(e.v("it"), "n")),
                            e.let("ba", e.mb.as_(e.fld(e.v("it"), "a"), _lo(e, "blk_ref"))),
                        ),
                    ),
                ),
                match_row(e.v("u"), e.seq()),
            ),
            # a union matched through a mutable whole borrow: the payload's plain field assigned, its owned field
            # replaced (the old block destroyed at once), in place: the union read after holds the new values
            "uwmut": e.seq(
                e.let("u", call("u_row", row())),
                e.seq(
                    e.let("b", e.mb.as_(e.v("u"), _lo(e, "u_mut"))),
                    match_row(e.v("b"), e.mb.set(e.fld(e.v("it"), "n"), e.mb.as_(e.n(7), _lo(e, "t_i32")))),
                ),
                match_row(e.v("u"), e.seq(e.let("n", e.fld(e.v("it"), "n")))),
            ),
            "uwmut_own": e.seq(
                e.let("u", call("u_row", row())),
                e.seq(
                    e.let("b", e.mb.as_(e.v("u"), _lo(e, "u_mut"))),
                    match_row(e.v("b"), e.seq(e.mb.set(e.fld(e.v("it"), "a"), block()), mid(1))),
                ),
                match_row(e.v("u"), e.seq()),
            ),
            # the payload taken whole (`ubwmv`) or its owned field taken (`ubfmv`) through the borrow: refused
            "ubwmv": e.seq(
                e.let("u", call("u_row", row())),
                e.let("b", e.mb.as_(e.v("u"), _lo(e, "u_ref"))),
                match_row(e.v("b"), e.seq(e.let("x", e.mb.as_(e.v("it"), _lo(e, "rec_t"))))),
            ),
            "ubfmv": e.seq(
                e.let("u", call("u_row", row())),
                e.let("b", e.mb.as_(e.v("u"), _lo(e, "u_ref"))),
                match_row(e.v("b"), e.seq(e.let("x", e.mb.as_(e.fld(e.v("it"), "a"), _lo(e, "blk_type"))))),
            ),
            # an element of a vec of unions (the element's place) borrowed shared and matched through the borrow,
            # directly and reached through a whole borrow of the vec (a mutable element place, borrowed shared)
            "vuref": e.seq(
                uvec(),
                upush(),
                e.let("b", e.mb.as_(uat0(e.v("v")), _lo(e, "u_ref"))),
                match_row(e.v("b"), e.seq(e.let("n", e.fld(e.v("it"), "n")))),
            ),
            # a union element matched in place (the element's place, not cast to a borrow first): the record payload
            # bound as a borrow of the element at the place's access, mutable through the owned vec (its plain field
            # assigned, its owned field replaced: the old block destroyed at once; read back after), shared through a
            # shared borrow of the vec (a field read, the owned field borrowed), mutable through a mutable one; the
            # vec pushed to after the case (the payload borrow ended with it)
            "upmut": e.seq(
                uvec(),
                upush(),
                match_row(
                    uat0(e.v("v")),
                    e.seq(
                        e.mb.set(e.fld(e.v("it"), "n"), i32(5)),
                        e.mb.set(e.fld(e.v("it"), "a"), block()),
                        mid(1),
                    ),
                ),
                n_is(uat0(e.v("v")), 5, 200 + number),
            ),
            "upref": e.seq(
                uvec(),
                upush(),
                e.let("vr", e.mb.as_(e.v("v"), _lo(e, "urows_ref"))),
                match_row(
                    uat0(e.v("vr")),
                    e.seq(
                        e.let("n", e.fld(e.v("it"), "n")),
                        e.let("ba", e.mb.as_(e.fld(e.v("it"), "a"), _lo(e, "blk_ref"))),
                    ),
                ),
            ),
            "upwmut": e.seq(
                uvec(),
                upush(),
                e.seq(
                    e.let("vm", e.mb.as_(e.v("v"), _lo(e, "urows_mut"))),
                    match_row(uat0(e.v("vm")), e.mb.set(e.fld(e.v("it"), "n"), i32(6))),
                ),
                n_is(uat0(e.v("v")), 6, 200 + number),
            ),
            "upafter": e.seq(
                uvec(),
                upush(),
                match_row(uat0(e.v("v")), e.seq(e.let("n", e.fld(e.v("it"), "n")))),
                upush(),
            ),
            # a record's union field matched in place through a borrow of the record, and through a vec element
            # holding the record: the payload's field assigned there, read back
            "uprf": e.seq(
                e.let("r", urec()),
                e.seq(
                    e.let("rb", e.mb.as_(e.v("r"), _lo(e, "urec_ref"))),
                    match_row(e.fld(e.v("rb"), "u"), e.seq(e.let("n", e.fld(e.v("it"), "n")))),
                ),
            ),
            "upvrf": e.seq(
                e.let("v", e.call(_lo(e, "urecs_new"), e.tup())),
                e.call(e.fld(e.v("v"), "push"), urec()),
                match_row(e.fld(uat0(e.v("v")), "u"), e.mb.set(e.fld(e.v("it"), "n"), i32(8))),
                n_is(e.fld(uat0(e.v("v")), "u"), 8, 200 + number),
            ),
            # refused while a case's payload borrow of a vec element lives: the payload taken whole (`upmv`) or its
            # owned field taken (`upfmv`), the vec pushed to (`uppush`), the element removed (`uprm`), the vec moved
            # away (`upout`: the borrow would outlive it); and a payload reached through a shared borrow of the vec
            # assigned (`upshset`)
            "upmv": e.seq(
                uvec(), upush(), match_row(uat0(e.v("v")), e.seq(e.let("x", e.mb.as_(e.v("it"), _lo(e, "rec_t")))))
            ),
            "upfmv": e.seq(
                uvec(),
                upush(),
                match_row(uat0(e.v("v")), e.seq(e.let("x", e.mb.as_(e.fld(e.v("it"), "a"), _lo(e, "blk_type"))))),
            ),
            "uppush": e.seq(
                uvec(), upush(), match_row(uat0(e.v("v")), e.seq(upush(), e.let("n", e.fld(e.v("it"), "n"))))
            ),
            "uprm": e.seq(
                uvec(),
                upush(),
                match_row(
                    uat0(e.v("v")),
                    e.seq(
                        e.let("o", e.call(e.fld(e.v("v"), "remove"), e.mb.as_(e.n(0), _lo(e, "t_usize")))),
                        e.let("n", e.fld(e.v("it"), "n")),
                    ),
                ),
            ),
            "upout": e.seq(
                uvec(),
                upush(),
                match_row(uat0(e.v("v")), e.seq(call("uvsink", e.v("v")), e.let("n", e.fld(e.v("it"), "n")))),
            ),
            "upshset": e.seq(
                uvec(),
                upush(),
                e.let("vr", e.mb.as_(e.v("v"), _lo(e, "urows_ref"))),
                match_row(uat0(e.v("vr")), e.mb.set(e.fld(e.v("it"), "n"), i32(5))),
            ),
            # a union holding an owned union borrowed whole, matched through the borrow and the payload (a reference
            # derived from it) matched again, as it is and cast to the inner union's borrow; the union read after
            "uuwref": e.seq(
                e.let("u", call("u_u", call("u_row", row()))),
                e.seq(
                    e.let("b", e.mb.as_(e.v("u"), _lo(e, "uu_ref"))),
                    e.match_of(
                        e.v("b"),
                        "ot",
                        None,
                        e.p("u", match_row(e.v("ot"), e.seq(e.let("n", e.fld(e.v("it"), "n"))))),
                        e.p("none", e.seq()),
                    ),
                ),
                e.match_of(e.v("u"), "ot", None, e.p("u", e.seq()), e.p("none", e.seq())),
            ),
            "uuwref_as": e.seq(
                e.let("u", call("u_u", call("u_row", row()))),
                e.seq(
                    e.let("b", e.mb.as_(e.v("u"), _lo(e, "uu_ref"))),
                    e.match_of(
                        e.v("b"),
                        "ot",
                        None,
                        e.p(
                            "u",
                            match_row(e.mb.as_(e.v("ot"), _lo(e, "u_ref")), e.seq(e.let("n", e.fld(e.v("it"), "n")))),
                        ),
                        e.p("none", e.seq()),
                    ),
                ),
                e.match_of(e.v("u"), "ot", None, e.p("u", e.seq()), e.p("none", e.seq())),
            ),
            "vuwref": e.seq(
                uvec(),
                upush(),
                e.let("vr", e.mb.as_(e.v("v"), _lo(e, "urows_ref"))),
                e.let("b", e.mb.as_(uat0(e.v("vr")), _lo(e, "u_ref"))),
                match_row(e.v("b"), e.seq(e.let("n", e.fld(e.v("it"), "n")))),
            ),
            "decl": e.seq(e.let("r", row("decl_t"))),
            "vec": e.seq(e.let("v", call("rows_new")), push()),
            "opt": e.seq(e.let("o", call("orow_some", row()))),
            "union": e.seq(e.let("u", call("u_row", row()))),
            # a bound record with an owned field moved into a union, an option and a vec
            "ubound": e.seq(e.let("r", row()), e.let("u", call("u_row", e.v("r")))),
            "obound": e.seq(e.let("r", row()), e.let("o", call("orow_some", e.v("r")))),
            "vbound": e.seq(e.let("r", row()), ovec(), e.call(e.fld(e.v("v"), "push"), e.v("r"))),
            # a record holding an option of an owned value: bound, moved, passed, put in a union
            "ropt": e.seq(e.let("r", ropt())),
            "ropt_mv": e.seq(e.let("r", ropt()), e.let("r2", e.v("r"))),
            "ropt_pass": e.seq(e.let("r", ropt()), call("rosink", e.v("r"))),
            "ropt_tu": e.seq(e.let("u", call("u_ro", ropt()))),
            # a module-level borrow type of a plain record holding an owner (`lt.ref_type`): the whole record read
            # through it, a field of it a borrow of the owner part
            "ropt_wref": e.seq(
                e.let("r", ropt()),
                e.let("b", e.mb.as_(e.v("r"), _lo(e, "ropt_ref"))),
                e.let("bn", e.fld(e.v("b"), "n")),
                e.let("bo", e.fld(e.v("b"), "o")),
            ),
            "ropt_u": e.seq(e.let("r", ropt()), e.let("u", call("u_ro", e.v("r")))),
            # the owned option field moved out (`move()` on the field's reference) and its payload moved into the case
            "ropt_fmv": e.seq(
                e.let("r", ropt()),
                e.match_of(fmove(), "fb", None, e.p("some", e.seq(e.let("fb2", e.v("fb")))), e.p("none", e.seq())),
            ),
            # moved out in both branches
            "ropt_fmvb": e.seq(
                e.let("r", ropt()),
                e.if_else(e.eq(cell(), e.n(base)), e.seq(e.let("x", fmove())), e.seq(e.let("y", fmove()))),
            ),
            "fmv2": e.seq(e.let("r", ropt()), e.let("x", fmove()), e.let("y", fmove())),
            "fmvbr1": e.seq(e.let("r", ropt()), e.if_only(e.eq(cell(), e.n(base)), e.seq(e.let("x", fmove())))),
            "fmvw": e.seq(e.let("r", ropt()), e.let("x", fmove()), call("rosink", e.v("r"))),
            "vown": e.seq(ovec(), push()),
            "vat": e.seq(ovec(), push(), e.let("k", e.fld(at0(), "n"))),
            "vref": e.seq(ovec(), push(), e.let("b", e.mb.as_(e.fld(at0(), "a"), _lo(e, "blk_ref")))),
            "vset": e.seq(ovec(), push(), e.mb.set(at0(), row()), mid(1)),
            "vbind": e.seq(ovec(), push(), e.let("r", at0())),
            "vmv": e.seq(ovec(), push(), e.let("b", e.fld(at0(), "a"))),
            "vpop": e.seq(ovec(), push(), e.let("o", e.call(e.fld(e.v("v"), "pop"), e.tup()))),
            "vrm": e.seq(ovec(), push(), push(), e.let("r", e.call(e.fld(e.v("v"), "remove"), e.n(0))), mid(0)),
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
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(
                    e.p("mod", e.v("ll")),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("main_fn_t")),
                    e.p("body", e.stage(e.seq(*stmts, e.ret(e.v("fails"))))),
                ),
            ),
        )
    )
    top.append(root_mode_finish(IR if err is not None else mode, e, e.v("platform"), e.v("ll")))
    return top
