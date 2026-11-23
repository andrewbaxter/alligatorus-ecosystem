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

ERROR_STEPS = [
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


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder, mode=APP):
    error_step = mode[4:] if mode.startswith("err_") else None
    top = []
    top.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    top.append(builder.let("ll", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
    top.append(builder.let("c", builder.import_local("libc", "libc-hosted.atz")))
    library = builder.use("llvm")
    for type_name in ["i32", "usize", "void"]:
        top.append(builder.let("t_" + type_name, builder.field(library, type_name)))
    top.append(builder.let("t_pv", builder.call(builder.field(library, "ptr"), builder.use("t_void"))))
    top.append(builder.let("t_pi32", builder.call(builder.field(library, "ptr"), builder.use("t_i32"))))
    top.append(builder.let("ptr_cast", builder.field(library, "ptr_cast")))
    top.append(
        builder.let(
            "main_fn_t",
            builder.call(
                builder.field(library, "fn"),
                builder.record(builder.entry("params", builder.tuple()), builder.entry("ret", builder.use("t_i32"))),
            ),
        )
    )
    top.append(
        builder.let(
            "destroy_fn_t",
            builder.call(
                builder.field(library, "fn"),
                builder.record(
                    builder.entry("params", builder.tuple(builder.use("t_pv"))),
                    builder.entry("ret", builder.use("t_void")),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "count",
            builder.call(
                builder.field(library, "alloc_dep"),
                builder.record(
                    builder.entry("name", builder.string("destroy_count")), builder.entry("ty", builder.use("t_i32"))
                ),
            ),
        )
    )

    def cell():
        return tm.pointer_at(
            builder,
            tm.convert(
                builder,
                _lower_use(builder, "ptr_cast"),
                builder.call(_lower_use(builder, "count"), builder.tuple()),
                _lower_use(builder, "t_pi32"),
            ),
            builder.number(0),
        )

    def function_dependency(name, parameters, parameter_types, result, body):
        return typed_func_dep(builder, library, name, parameters, parameter_types, result, body)

    # a block's destroy counts and frees it
    top.append(
        function_dependency(
            "destroy",
            ["p"],
            ["t_pv"],
            "t_void",
            builder.sequence(
                builder.module_builder.set(cell(), builder.module_builder.operator_add(cell(), builder.number(1))),
                builder.call(builder.field(_lower_use(builder, "c"), "free"), builder.use("p")),
            ),
        )
    )
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
    top.append(
        builder.let(
            "blk",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("t_pv")),
                    builder.entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("destroy")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    for member in ["type", "own", "ref", "mut"]:
        top.append(builder.let("blk_" + member, builder.field(builder.use("blk"), member)))
    fields = builder.record(builder.entry("a", builder.use("blk_type")), builder.entry("n", builder.use("t_i32")))
    top.append(builder.let("rec_t", builder.call(builder.field(library, "record"), fields)))
    top.append(
        builder.let(
            "rec2_t",
            builder.call(
                builder.field(library, "record"),
                builder.record(
                    builder.entry("a", builder.use("blk_type")),
                    builder.entry("b", builder.use("blk_type")),
                    builder.entry("n", builder.use("t_i32")),
                ),
            ),
        )
    )
    top.append(
        builder.let("decl_t", builder.call(builder.field(library, "record_declare"), builder.string("orec_row")))
    )
    top.append(
        builder.call(
            builder.field(library, "record_impl"),
            builder.record(builder.entry("rec", builder.use("decl_t")), builder.entry("fields", fields)),
        )
    )
    top.append(builder.let("vec", builder.import_local("vec", "vec-llvm.atz")))
    top.append(builder.let("rows", builder.call(builder.field(builder.use("vec"), "type"), builder.use("rec_t"))))
    top.append(builder.let("rows_new", builder.field(builder.use("rows"), "new")))
    top.append(builder.let("rows_ref", builder.field(builder.use("rows"), "ref")))
    top.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    top.append(builder.let("orow", builder.call(builder.field(builder.use("option"), "type"), builder.use("rec_t"))))
    top.append(builder.let("orow_some", builder.field(builder.use("orow"), "some")))
    top.append(builder.let("union", builder.import_local("union", "union-llvm.atz")))
    top.append(
        builder.let(
            "ud",
            builder.call(
                builder.field(builder.use("union"), "declare"),
                builder.tuple(builder.string("row"), builder.string("none")),
            ),
        )
    )
    top.append(
        builder.let(
            "ui",
            builder.call(
                builder.field(builder.use("union"), "impl"),
                builder.record(
                    builder.entry("union", builder.field(builder.use("ud"), "raw")),
                    builder.entry(
                        "payloads",
                        builder.record(
                            builder.entry("row", builder.use("rec_t")), builder.entry("none", builder.use("t_i32"))
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "u_row", builder.call(builder.field(builder.field(builder.use("ui"), "make"), "get"), builder.string("row"))
        )
    )
    top.append(builder.let("u_t", builder.field(builder.use("ui"), "type")))
    # the union's whole borrow (lifetimes.atz's `ref` over it: it reads as its tuple) and a vec of unions
    top.append(builder.let("u_ref", builder.field(builder.use("ui"), "ref")))
    top.append(builder.let("u_mut", builder.field(builder.use("ui"), "mut")))
    top.append(builder.let("urows", builder.call(builder.field(builder.use("vec"), "type"), builder.use("u_t"))))
    top.append(builder.let("urows_new", builder.field(builder.use("urows"), "new")))
    top.append(builder.let("urows_ref", builder.field(builder.use("urows"), "ref")))
    top.append(builder.let("urows_mut", builder.field(builder.use("urows"), "mut")))
    top.append(builder.let("urows_t", builder.field(builder.use("urows"), "type")))
    # a record holding the union (its field matched in place) and a vec of such records
    top.append(
        builder.let(
            "urec_t",
            builder.call(
                builder.field(library, "record"),
                builder.record(builder.entry("u", builder.use("u_t")), builder.entry("n", builder.use("t_i32"))),
            ),
        )
    )
    top.append(builder.let("urecs", builder.call(builder.field(builder.use("vec"), "type"), builder.use("urec_t"))))
    top.append(builder.let("urecs_new", builder.field(builder.use("urecs"), "new")))
    top.append(
        builder.let(
            "ud2",
            builder.call(
                builder.field(builder.use("union"), "declare"), builder.tuple(builder.string("b"), builder.string("n"))
            ),
        )
    )
    top.append(
        builder.let(
            "ui2",
            builder.call(
                builder.field(builder.use("union"), "impl"),
                builder.record(
                    builder.entry("union", builder.field(builder.use("ud2"), "raw")),
                    builder.entry(
                        "payloads",
                        builder.record(
                            builder.entry("b", builder.use("blk_type")),
                            builder.entry("n", builder.field(library, "unit")),
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "u_b", builder.call(builder.field(builder.field(builder.use("ui2"), "make"), "get"), builder.string("b"))
        )
    )
    # a union holding the union over the record (nested owned unions), and its whole borrow
    top.append(
        builder.let(
            "ud4",
            builder.call(
                builder.field(builder.use("union"), "declare"),
                builder.tuple(builder.string("u"), builder.string("none")),
            ),
        )
    )
    top.append(
        builder.let(
            "ui4",
            builder.call(
                builder.field(builder.use("union"), "impl"),
                builder.record(
                    builder.entry("union", builder.field(builder.use("ud4"), "raw")),
                    builder.entry(
                        "payloads",
                        builder.record(
                            builder.entry("u", builder.use("u_t")),
                            builder.entry("none", builder.field(library, "unit")),
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "u_u", builder.call(builder.field(builder.field(builder.use("ui4"), "make"), "get"), builder.string("u"))
        )
    )
    top.append(builder.let("uu_ref", builder.field(builder.use("ui4"), "ref")))
    # a record holding an option of an owned block, and a union over it
    top.append(builder.let("oblk", builder.call(builder.field(builder.use("option"), "type"), builder.use("blk_type"))))
    top.append(builder.let("oblk_some", builder.field(builder.use("oblk"), "some")))
    top.append(
        builder.let(
            "ropt_t",
            builder.call(
                builder.field(library, "record"),
                builder.record(
                    builder.entry("o", builder.field(builder.use("oblk"), "type")),
                    builder.entry("n", builder.use("t_i32")),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "ud3",
            builder.call(
                builder.field(builder.use("union"), "declare"),
                builder.tuple(builder.string("ro"), builder.string("none")),
            ),
        )
    )
    top.append(
        builder.let(
            "ui3",
            builder.call(
                builder.field(builder.use("union"), "impl"),
                builder.record(
                    builder.entry("union", builder.field(builder.use("ud3"), "raw")),
                    builder.entry(
                        "payloads",
                        builder.record(
                            builder.entry("ro", builder.use("ropt_t")),
                            builder.entry("none", builder.field(library, "unit")),
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "u_ro", builder.call(builder.field(builder.field(builder.use("ui3"), "make"), "get"), builder.string("ro"))
        )
    )
    top.append(function_dependency("usink", ["q"], ["u_t"], "t_void", builder.sequence()))
    top.append(function_dependency("uvsink", ["q"], ["urows_t"], "t_void", builder.sequence()))
    top.append(function_dependency("sink", ["q"], ["rec_t"], "t_void", builder.sequence()))
    top.append(function_dependency("rosink", ["q"], ["ropt_t"], "t_void", builder.sequence()))
    top.append(
        function_dependency(
            "take_a",
            ["q"],
            ["rec_t"],
            "t_void",
            builder.sequence(builder.let("qa", builder.field(builder.use("q"), "a"))),
        )
    )
    top.append(function_dependency("bsink", ["q"], ["blk_type"], "t_void", builder.sequence()))
    top.append(
        builder.let(
            "orec",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("rec_t")),
                    builder.entry(
                        "destroy", builder.stage(builder.call(builder.lower(builder.use("sink")), builder.use("self")))
                    ),
                ),
            ),
        )
    )
    for member in ["type", "own", "ref", "mut"]:
        top.append(builder.let("orec_" + member, builder.field(builder.use("orec"), member)))
    top.append(function_dependency("sink2", ["q"], ["rec2_t"], "t_void", builder.sequence()))
    top.append(
        builder.let(
            "prec_t",
            builder.call(builder.field(library, "record"), builder.record(builder.entry("n", builder.use("t_i32")))),
        )
    )
    top.append(function_dependency("sink3", ["q"], ["prec_t"], "t_void", builder.sequence()))
    top.append(
        builder.let(
            "oprec",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("prec_t")),
                    builder.entry(
                        "destroy", builder.stage(builder.call(builder.lower(builder.use("sink3")), builder.use("self")))
                    ),
                ),
            ),
        )
    )
    for member in ["type", "own"]:
        top.append(builder.let("oprec_" + member, builder.field(builder.use("oprec"), member)))
    top.append(function_dependency("osink", ["q"], ["orec_type"], "t_void", builder.sequence()))
    top.append(
        function_dependency(
            "osinkr",
            ["q"],
            ["orec_ref"],
            "t_void",
            builder.sequence(
                builder.let("qn", builder.field(builder.use("q"), "n")),
                builder.let(
                    "qa",
                    builder.module_builder.as_(builder.field(builder.use("q"), "a"), _lower_use(builder, "blk_ref")),
                ),
            ),
        )
    )
    if error_step == "bpmv":
        # a field taken as owned through a borrowed record parameter
        top.append(
            function_dependency(
                "pmv",
                ["q"],
                ["orec_ref"],
                "t_void",
                builder.sequence(
                    builder.let(
                        "x",
                        builder.module_builder.as_(
                            builder.field(builder.use("q"), "a"), _lower_use(builder, "blk_type")
                        ),
                    )
                ),
            )
        )

    def block():
        return builder.module_builder.as_(
            builder.call(builder.field(_lower_use(builder, "c"), "malloc"), builder.number(16)),
            _lower_use(builder, "blk_own"),
        )

    def row(type_name="rec_t"):
        return builder.module_builder.as_(
            builder.record(
                builder.entry("a", block()),
                builder.entry("n", builder.module_builder.as_(builder.number(1), _lower_use(builder, "t_i32"))),
            ),
            _lower_use(builder, type_name),
        )

    def row2():
        return builder.module_builder.as_(
            builder.record(
                builder.entry("a", block()),
                builder.entry("n", builder.module_builder.as_(builder.number(1), _lower_use(builder, "t_i32"))),
                builder.entry("b", block()),
            ),
            _lower_use(builder, "rec2_t"),
        )

    # a function returning its own owned local: the return moves it out (`mkb`); one returning a record (`mkr`)
    top.append(
        function_dependency(
            "mkb", [], [], "blk_type", builder.sequence(builder.let("b", block()), builder.return_(builder.use("b")))
        )
    )
    top.append(
        function_dependency(
            "mkr", [], [], "rec_t", builder.sequence(builder.let("r", row()), builder.return_(builder.use("r")))
        )
    )
    # lifetime functions (lifetimes.atz)
    top.append(builder.let("lt", builder.import_local("lifetimes", "lifetimes-sys.atz")))
    top.append(
        builder.let("ropt_ref", builder.call(builder.field(builder.use("lt"), "ref_type"), builder.use("ropt_t")))
    )
    top.append(
        builder.let("urec_ref", builder.call(builder.field(builder.use("lt"), "ref_type"), builder.use("urec_t")))
    )
    # a borrow type over the plain record holding an owned option field

    def lifetime_function(name, parameters, types, result, body):
        """A lifetime function `name`: each borrow parameter an input at its own level, the result the output."""
        top.extend(lifetime_func_deps(builder, library, builder.use("lt"), name, parameters, types, result, body))

    # `idf(b: mut blk) -> mut blk` returns its parameter; `nestf` returns a call's result over its parameter (Rust's
    # `fn nestf<'a>(b: &'a mut B) -> &'a mut B { idf(b) }`); `twof` returns either of two inputs
    lifetime_function("idf", ["b"], ["blk_mut"], "blk_mut", builder.sequence(builder.return_(builder.use("b"))))
    lifetime_function(
        "nestf",
        ["b"],
        ["blk_mut"],
        "blk_mut",
        builder.sequence(builder.return_(builder.call(_lower_use(builder, "idf"), builder.use("b")))),
    )
    lifetime_function(
        "twof",
        ["b", "c"],
        ["blk_mut", "blk_mut"],
        "blk_mut",
        builder.sequence(
            builder.return_(
                builder.if_else(builder.equal(cell(), builder.number(0)), builder.use("b"), builder.use("c"))
            )
        ),
    )
    if error_step == "lfbad":
        # a local's borrow returned
        lifetime_function(
            "badf",
            ["b"],
            ["blk_mut"],
            "blk_mut",
            builder.sequence(
                builder.let("y", block()),
                builder.return_(builder.module_builder.as_(builder.use("y"), _lower_use(builder, "blk_mut"))),
            ),
        )
    if error_step == "lfrefmut":
        # a shared input as a mutable result
        lifetime_function("rmf", ["b"], ["blk_ref"], "blk_mut", builder.sequence(builder.return_(builder.use("b"))))

    def let_rows():
        return builder.let("v", builder.call(_lower_use(builder, "rows_new"), builder.tuple()))

    def move_option_field():
        return builder.call(builder.field(builder.field(builder.use("r"), "o"), "move"), builder.tuple())

    def option_row():
        return builder.module_builder.as_(
            builder.record(
                builder.entry("o", builder.call(_lower_use(builder, "oblk_some"), block())),
                builder.entry("n", builder.module_builder.as_(builder.number(1), _lower_use(builder, "t_i32"))),
            ),
            _lower_use(builder, "ropt_t"),
        )

    def push_row():
        return builder.call(builder.field(builder.use("v"), "push"), row())

    def first_row():
        return builder.call(
            builder.field(builder.use("v"), "at"),
            builder.module_builder.as_(builder.number(0), _lower_use(builder, "t_usize")),
        )

    def let_union_rows():
        return builder.let("v", builder.call(_lower_use(builder, "urows_new"), builder.tuple()))

    def push_union_row():
        return builder.call(builder.field(builder.use("v"), "push"), builder.call(_lower_use(builder, "u_row"), row()))

    def first_element(vector):
        return builder.call(
            builder.field(vector, "at"), builder.module_builder.as_(builder.number(0), _lower_use(builder, "t_usize"))
        )

    def i32(number):
        return builder.module_builder.as_(builder.number(number), _lower_use(builder, "t_i32"))

    def fail(code):
        return builder.if_only(
            builder.equal(builder.use("fails"), i32(0)), builder.module_builder.set(builder.use("fails"), i32(code))
        )

    def call(name, *arguments):
        return builder.call(
            _lower_use(builder, name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def match_row(union, arm):
        return builder.match_of(union, "it", None, builder.entry("row", arm), builder.entry("none", builder.sequence()))

    def union_record():
        return builder.module_builder.as_(
            builder.record(
                builder.entry("u", builder.call(_lower_use(builder, "u_row"), row())), builder.entry("n", i32(2))
            ),
            _lower_use(builder, "urec_t"),
        )

    def row_number_is(union, expected, code):
        """Statement: `fail(code)` unless the row payload of the union `v` holds `n == k`."""
        return match_row(
            union,
            builder.if_only(
                builder.not_(builder.equal(builder.field(builder.use("it"), "n"), i32(expected))), fail(code)
            ),
        )

    def steps(base, number):
        """The steps: `base` the destroy count before the step, `number` its number (for a count checked inside)."""

        def check_inside(added):
            return builder.if_only(
                builder.not_(builder.equal(cell(), builder.number(base + added))), fail(100 + number)
            )

        return {
            "s1": builder.sequence(builder.let("r", row())),
            "s2": builder.sequence(
                builder.let("r", row()),
                builder.let(
                    "b",
                    builder.module_builder.as_(builder.field(builder.use("r"), "a"), _lower_use(builder, "blk_ref")),
                ),
            ),
            "s3": builder.sequence(
                builder.let("r", row()),
                builder.module_builder.set(builder.field(builder.use("r"), "a"), block()),
                check_inside(1),
            ),
            "bind": builder.sequence(builder.let("r", row()), builder.let("b", builder.field(builder.use("r"), "a"))),
            "mv": builder.sequence(builder.let("r", row()), builder.let("r2", builder.use("r"))),
            "pass": builder.sequence(builder.let("r", row()), call("sink", builder.use("r"))),
            "tmp": builder.sequence(builder.let("n", builder.field(row(), "n"))),
            "own": builder.sequence(builder.let("r", row("orec_own"))),
            "own_ref": builder.sequence(
                builder.let("r", row("orec_own")),
                builder.let(
                    "b",
                    builder.module_builder.as_(builder.field(builder.use("r"), "a"), _lower_use(builder, "blk_ref")),
                ),
            ),
            "own_wref": builder.sequence(
                builder.let("r", row("orec_own")),
                builder.let("b", builder.module_builder.as_(builder.use("r"), _lower_use(builder, "orec_ref"))),
                builder.let("n", builder.field(builder.use("b"), "n")),
                builder.let(
                    "ba",
                    builder.module_builder.as_(builder.field(builder.use("b"), "a"), _lower_use(builder, "blk_ref")),
                ),
                builder.let("bb", builder.field(builder.use("b"), "a")),
                builder.let("n2", builder.field(builder.use("r"), "n")),
            ),
            "own_pref": builder.sequence(
                builder.let("r", row("orec_own")),
                call("osinkr", builder.use("r")),
                builder.let("n2", builder.field(builder.use("r"), "n")),
            ),
            "own_prefb": builder.sequence(
                builder.let("r", row("orec_own")),
                builder.let("b", builder.module_builder.as_(builder.use("r"), _lower_use(builder, "orec_ref"))),
                call("osinkr", builder.use("b")),
                builder.let("n2", builder.field(builder.use("r"), "n")),
            ),
            # a mutable whole borrow: a field read and assigned through it (the old block drops at once), a field
            # borrowed through it, the record read after
            "own_wmut": builder.sequence(
                builder.let("r", row("orec_own")),
                builder.sequence(
                    builder.let("b", builder.module_builder.as_(builder.use("r"), _lower_use(builder, "orec_mut"))),
                    builder.let("n", builder.field(builder.use("b"), "n")),
                    builder.module_builder.set(builder.field(builder.use("b"), "a"), block()),
                    check_inside(1),
                    builder.let(
                        "ba",
                        builder.module_builder.as_(
                            builder.field(builder.use("b"), "a"), _lower_use(builder, "blk_ref")
                        ),
                    ),
                ),
                builder.let("n2", builder.field(builder.use("r"), "n")),
            ),
            # the whole record assigned through a mutable whole borrow (the old record drops at once)
            "own_wmset": builder.sequence(
                builder.let("r", row("orec_own")),
                builder.sequence(
                    builder.let("b", builder.module_builder.as_(builder.use("r"), _lower_use(builder, "orec_mut"))),
                    builder.module_builder.set(builder.use("b"), row("orec_own")),
                    check_inside(1),
                ),
                builder.let("n2", builder.field(builder.use("r"), "n")),
            ),
            # a temporary owned record passed directly to a parameter taking its borrow: refused (a borrow needs a
            # binding, or the owner moves into an owned parameter)
            "ptmp": builder.sequence(call("osinkr", row("orec_own"))),
            "bpmv": builder.sequence(builder.let("r", row("orec_own")), call("pmv", builder.use("r"))),
            "bwmv": builder.sequence(
                builder.let("r", row("orec_own")),
                builder.let("b", builder.module_builder.as_(builder.use("r"), _lower_use(builder, "orec_ref"))),
                builder.let(
                    "x",
                    builder.module_builder.as_(builder.field(builder.use("b"), "a"), _lower_use(builder, "blk_type")),
                ),
            ),
            "vwref": builder.sequence(
                let_rows(),
                push_row(),
                builder.let("b", builder.module_builder.as_(builder.use("v"), _lower_use(builder, "rows_ref"))),
            ),
            "blk_wref": builder.sequence(
                builder.let("x", block()),
                builder.let("p", builder.module_builder.as_(builder.use("x"), _lower_use(builder, "blk_ref"))),
                builder.let("p2", builder.module_builder.as_(builder.use("x"), _lower_use(builder, "blk_ref"))),
            ),
            "own_bind": builder.sequence(
                builder.let("r", row("orec_own")), builder.let("b", builder.field(builder.use("r"), "a"))
            ),
            "own_mv": builder.sequence(builder.let("r", row("orec_own")), builder.let("r2", builder.use("r"))),
            "own_pass": builder.sequence(builder.let("r", row("orec_own")), call("osink", builder.use("r"))),
            "oprec_mv": builder.sequence(
                builder.let(
                    "r",
                    builder.module_builder.as_(
                        builder.record(builder.entry("n", i32(1))), _lower_use(builder, "oprec_own")
                    ),
                ),
                builder.let("r2", builder.use("r")),
            ),
            "own_move": builder.sequence(
                builder.let("r", row("orec_own")),
                builder.let("r2", builder.call(builder.field(builder.use("r"), "move"), builder.tuple())),
            ),
            "own_set": builder.sequence(
                builder.let("r", row("orec_own")),
                builder.module_builder.set(builder.field(builder.use("r"), "a"), block()),
                check_inside(1),
            ),
            "omv": builder.sequence(builder.let("b", block()), builder.let("b2", builder.use("b"))),
            "opass": builder.sequence(builder.let("b", block()), call("bsink", builder.use("b"))),
            "ouse": builder.sequence(
                builder.let("b", block()), builder.let("b2", builder.use("b")), builder.let("b3", builder.use("b"))
            ),
            "pm2": builder.sequence(
                builder.let("r", row()),
                builder.let("b", builder.field(builder.use("r"), "a")),
                builder.let("c", builder.field(builder.use("r"), "a")),
            ),
            "pmw": builder.sequence(
                builder.let("r", row()),
                builder.let("b", builder.field(builder.use("r"), "a")),
                call("sink", builder.use("r")),
            ),
            "br1": builder.sequence(
                builder.let("r", row()),
                builder.if_only(
                    builder.equal(cell(), builder.number(base)),
                    builder.sequence(builder.let("b", builder.field(builder.use("r"), "a"))),
                ),
            ),
            "br2": builder.sequence(
                builder.let("r", row()),
                builder.if_else(
                    builder.equal(cell(), builder.number(base)),
                    builder.sequence(builder.let("b", builder.field(builder.use("r"), "a"))),
                    builder.sequence(builder.let("c", builder.field(builder.use("r"), "a"))),
                ),
            ),
            "revive": builder.sequence(
                builder.let("r", row()),
                builder.let("b", builder.field(builder.use("r"), "a")),
                builder.module_builder.set(builder.field(builder.use("r"), "a"), block()),
            ),
            "param": builder.sequence(call("take_a", row())),
            "setw": builder.sequence(
                builder.let("r", row()), builder.module_builder.set(builder.use("r"), row()), check_inside(1)
            ),
            "two_mv": builder.sequence(builder.let("r", row2()), builder.let("r2", builder.use("r"))),
            "two_pass": builder.sequence(builder.let("r", row2()), call("sink2", builder.use("r"))),
            "um": builder.sequence(
                builder.let("u", call("u_row", row())),
                match_row(builder.use("u"), builder.sequence(builder.let("rr", builder.use("it")))),
            ),
            "uset": builder.sequence(
                builder.let("u", call("u_row", row())),
                builder.module_builder.set(builder.use("u"), call("u_row", row())),
                check_inside(1),
            ),
            "upass": builder.sequence(builder.let("u", call("u_row", row())), call("usink", builder.use("u"))),
            "uleft": builder.sequence(
                builder.let("u", call("u_row", row())), match_row(builder.use("u"), builder.sequence())
            ),
            "utmp": builder.sequence(
                match_row(call("u_row", row()), builder.sequence(builder.let("rr", builder.use("it"))))
            ),
            "umuse": builder.sequence(
                builder.let("u", call("u_row", row())),
                match_row(builder.use("u"), builder.sequence(builder.let("rr", builder.use("it")))),
                call("usink", builder.use("u")),
            ),
            "ubm": builder.sequence(
                builder.let("u", call("u_b", block())),
                builder.match_of(
                    builder.use("u"),
                    "it",
                    None,
                    builder.entry("b", builder.sequence(builder.let("rr", builder.use("it")))),
                    builder.entry("n", builder.sequence()),
                ),
            ),
            "ubv": builder.sequence(
                builder.let("u", call("u_b", block())),
                builder.let(
                    "t",
                    builder.match_of(
                        builder.use("u"), "it", None, builder.entry("b", i32(1)), builder.entry("n", i32(0))
                    ),
                ),
            ),
            # a union holding a record borrowed whole, matched through the borrow: the payload is a reference derived
            # from it (a field read, a field borrowed), the union read after
            "uwref": builder.sequence(
                builder.let("u", call("u_row", row())),
                builder.sequence(
                    builder.let("b", builder.module_builder.as_(builder.use("u"), _lower_use(builder, "u_ref"))),
                    match_row(
                        builder.use("b"),
                        builder.sequence(
                            builder.let("n", builder.field(builder.use("it"), "n")),
                            builder.let(
                                "ba",
                                builder.module_builder.as_(
                                    builder.field(builder.use("it"), "a"), _lower_use(builder, "blk_ref")
                                ),
                            ),
                        ),
                    ),
                ),
                match_row(builder.use("u"), builder.sequence()),
            ),
            # a union matched through a mutable whole borrow: the payload's plain field assigned, its owned field
            # replaced (the old block destroyed at once), in place: the union read after holds the new values
            "uwmut": builder.sequence(
                builder.let("u", call("u_row", row())),
                builder.sequence(
                    builder.let("b", builder.module_builder.as_(builder.use("u"), _lower_use(builder, "u_mut"))),
                    match_row(
                        builder.use("b"),
                        builder.module_builder.set(
                            builder.field(builder.use("it"), "n"),
                            builder.module_builder.as_(builder.number(7), _lower_use(builder, "t_i32")),
                        ),
                    ),
                ),
                match_row(builder.use("u"), builder.sequence(builder.let("n", builder.field(builder.use("it"), "n")))),
            ),
            "uwmut_own": builder.sequence(
                builder.let("u", call("u_row", row())),
                builder.sequence(
                    builder.let("b", builder.module_builder.as_(builder.use("u"), _lower_use(builder, "u_mut"))),
                    match_row(
                        builder.use("b"),
                        builder.sequence(
                            builder.module_builder.set(builder.field(builder.use("it"), "a"), block()), check_inside(1)
                        ),
                    ),
                ),
                match_row(builder.use("u"), builder.sequence()),
            ),
            # the payload taken whole (`ubwmv`) or its owned field taken (`ubfmv`) through the borrow: refused
            "ubwmv": builder.sequence(
                builder.let("u", call("u_row", row())),
                builder.let("b", builder.module_builder.as_(builder.use("u"), _lower_use(builder, "u_ref"))),
                match_row(
                    builder.use("b"),
                    builder.sequence(
                        builder.let("x", builder.module_builder.as_(builder.use("it"), _lower_use(builder, "rec_t")))
                    ),
                ),
            ),
            "ubfmv": builder.sequence(
                builder.let("u", call("u_row", row())),
                builder.let("b", builder.module_builder.as_(builder.use("u"), _lower_use(builder, "u_ref"))),
                match_row(
                    builder.use("b"),
                    builder.sequence(
                        builder.let(
                            "x",
                            builder.module_builder.as_(
                                builder.field(builder.use("it"), "a"), _lower_use(builder, "blk_type")
                            ),
                        )
                    ),
                ),
            ),
            # an element of a vec of unions (the element's place) borrowed shared and matched through the borrow,
            # directly and reached through a whole borrow of the vec (a mutable element place, borrowed shared)
            "vuref": builder.sequence(
                let_union_rows(),
                push_union_row(),
                builder.let(
                    "b", builder.module_builder.as_(first_element(builder.use("v")), _lower_use(builder, "u_ref"))
                ),
                match_row(builder.use("b"), builder.sequence(builder.let("n", builder.field(builder.use("it"), "n")))),
            ),
            # a union element matched in place (the element's place, not cast to a borrow first): the record payload
            # bound as a borrow of the element at the place's access, mutable through the owned vec (its plain field
            # assigned, its owned field replaced: the old block destroyed at once; read back after), shared through a
            # shared borrow of the vec (a field read, the owned field borrowed), mutable through a mutable one; the
            # vec pushed to after the case (the payload borrow ended with it)
            "upmut": builder.sequence(
                let_union_rows(),
                push_union_row(),
                match_row(
                    first_element(builder.use("v")),
                    builder.sequence(
                        builder.module_builder.set(builder.field(builder.use("it"), "n"), i32(5)),
                        builder.module_builder.set(builder.field(builder.use("it"), "a"), block()),
                        check_inside(1),
                    ),
                ),
                row_number_is(first_element(builder.use("v")), 5, 200 + number),
            ),
            "upref": builder.sequence(
                let_union_rows(),
                push_union_row(),
                builder.let("vr", builder.module_builder.as_(builder.use("v"), _lower_use(builder, "urows_ref"))),
                match_row(
                    first_element(builder.use("vr")),
                    builder.sequence(
                        builder.let("n", builder.field(builder.use("it"), "n")),
                        builder.let(
                            "ba",
                            builder.module_builder.as_(
                                builder.field(builder.use("it"), "a"), _lower_use(builder, "blk_ref")
                            ),
                        ),
                    ),
                ),
            ),
            "upwmut": builder.sequence(
                let_union_rows(),
                push_union_row(),
                builder.sequence(
                    builder.let("vm", builder.module_builder.as_(builder.use("v"), _lower_use(builder, "urows_mut"))),
                    match_row(
                        first_element(builder.use("vm")),
                        builder.module_builder.set(builder.field(builder.use("it"), "n"), i32(6)),
                    ),
                ),
                row_number_is(first_element(builder.use("v")), 6, 200 + number),
            ),
            "upafter": builder.sequence(
                let_union_rows(),
                push_union_row(),
                match_row(
                    first_element(builder.use("v")),
                    builder.sequence(builder.let("n", builder.field(builder.use("it"), "n"))),
                ),
                push_union_row(),
            ),
            # a record's union field matched in place through a borrow of the record, and through a vec element
            # holding the record: the payload's field assigned there, read back
            "uprf": builder.sequence(
                builder.let("r", union_record()),
                builder.sequence(
                    builder.let("rb", builder.module_builder.as_(builder.use("r"), _lower_use(builder, "urec_ref"))),
                    match_row(
                        builder.field(builder.use("rb"), "u"),
                        builder.sequence(builder.let("n", builder.field(builder.use("it"), "n"))),
                    ),
                ),
            ),
            "upvrf": builder.sequence(
                builder.let("v", builder.call(_lower_use(builder, "urecs_new"), builder.tuple())),
                builder.call(builder.field(builder.use("v"), "push"), union_record()),
                match_row(
                    builder.field(first_element(builder.use("v")), "u"),
                    builder.module_builder.set(builder.field(builder.use("it"), "n"), i32(8)),
                ),
                row_number_is(builder.field(first_element(builder.use("v")), "u"), 8, 200 + number),
            ),
            # refused while a case's payload borrow of a vec element lives: the payload taken whole (`upmv`) or its
            # owned field taken (`upfmv`), the vec pushed to (`uppush`), the element removed (`uprm`), the vec moved
            # away (`upout`: the borrow would outlive it); and a payload reached through a shared borrow of the vec
            # assigned (`upshset`)
            "upmv": builder.sequence(
                let_union_rows(),
                push_union_row(),
                match_row(
                    first_element(builder.use("v")),
                    builder.sequence(
                        builder.let("x", builder.module_builder.as_(builder.use("it"), _lower_use(builder, "rec_t")))
                    ),
                ),
            ),
            "upfmv": builder.sequence(
                let_union_rows(),
                push_union_row(),
                match_row(
                    first_element(builder.use("v")),
                    builder.sequence(
                        builder.let(
                            "x",
                            builder.module_builder.as_(
                                builder.field(builder.use("it"), "a"), _lower_use(builder, "blk_type")
                            ),
                        )
                    ),
                ),
            ),
            "uppush": builder.sequence(
                let_union_rows(),
                push_union_row(),
                match_row(
                    first_element(builder.use("v")),
                    builder.sequence(push_union_row(), builder.let("n", builder.field(builder.use("it"), "n"))),
                ),
            ),
            "uprm": builder.sequence(
                let_union_rows(),
                push_union_row(),
                match_row(
                    first_element(builder.use("v")),
                    builder.sequence(
                        builder.let(
                            "o",
                            builder.call(
                                builder.field(builder.use("v"), "remove"),
                                builder.module_builder.as_(builder.number(0), _lower_use(builder, "t_usize")),
                            ),
                        ),
                        builder.let("n", builder.field(builder.use("it"), "n")),
                    ),
                ),
            ),
            "upout": builder.sequence(
                let_union_rows(),
                push_union_row(),
                match_row(
                    first_element(builder.use("v")),
                    builder.sequence(
                        call("uvsink", builder.use("v")), builder.let("n", builder.field(builder.use("it"), "n"))
                    ),
                ),
            ),
            "upshset": builder.sequence(
                let_union_rows(),
                push_union_row(),
                builder.let("vr", builder.module_builder.as_(builder.use("v"), _lower_use(builder, "urows_ref"))),
                match_row(
                    first_element(builder.use("vr")),
                    builder.module_builder.set(builder.field(builder.use("it"), "n"), i32(5)),
                ),
            ),
            # a union holding an owned union borrowed whole, matched through the borrow and the payload (a reference
            # derived from it) matched again, as it is and cast to the inner union's borrow; the union read after
            "uuwref": builder.sequence(
                builder.let("u", call("u_u", call("u_row", row()))),
                builder.sequence(
                    builder.let("b", builder.module_builder.as_(builder.use("u"), _lower_use(builder, "uu_ref"))),
                    builder.match_of(
                        builder.use("b"),
                        "ot",
                        None,
                        builder.entry(
                            "u",
                            match_row(
                                builder.use("ot"),
                                builder.sequence(builder.let("n", builder.field(builder.use("it"), "n"))),
                            ),
                        ),
                        builder.entry("none", builder.sequence()),
                    ),
                ),
                builder.match_of(
                    builder.use("u"),
                    "ot",
                    None,
                    builder.entry("u", builder.sequence()),
                    builder.entry("none", builder.sequence()),
                ),
            ),
            "uuwref_as": builder.sequence(
                builder.let("u", call("u_u", call("u_row", row()))),
                builder.sequence(
                    builder.let("b", builder.module_builder.as_(builder.use("u"), _lower_use(builder, "uu_ref"))),
                    builder.match_of(
                        builder.use("b"),
                        "ot",
                        None,
                        builder.entry(
                            "u",
                            match_row(
                                builder.module_builder.as_(builder.use("ot"), _lower_use(builder, "u_ref")),
                                builder.sequence(builder.let("n", builder.field(builder.use("it"), "n"))),
                            ),
                        ),
                        builder.entry("none", builder.sequence()),
                    ),
                ),
                builder.match_of(
                    builder.use("u"),
                    "ot",
                    None,
                    builder.entry("u", builder.sequence()),
                    builder.entry("none", builder.sequence()),
                ),
            ),
            "vuwref": builder.sequence(
                let_union_rows(),
                push_union_row(),
                builder.let("vr", builder.module_builder.as_(builder.use("v"), _lower_use(builder, "urows_ref"))),
                builder.let(
                    "b", builder.module_builder.as_(first_element(builder.use("vr")), _lower_use(builder, "u_ref"))
                ),
                match_row(builder.use("b"), builder.sequence(builder.let("n", builder.field(builder.use("it"), "n")))),
            ),
            "decl": builder.sequence(builder.let("r", row("decl_t"))),
            "vec": builder.sequence(builder.let("v", call("rows_new")), push_row()),
            "opt": builder.sequence(builder.let("o", call("orow_some", row()))),
            "union": builder.sequence(builder.let("u", call("u_row", row()))),
            # a bound record with an owned field moved into a union, an option and a vec
            "ubound": builder.sequence(builder.let("r", row()), builder.let("u", call("u_row", builder.use("r")))),
            "obound": builder.sequence(builder.let("r", row()), builder.let("o", call("orow_some", builder.use("r")))),
            "vbound": builder.sequence(
                builder.let("r", row()),
                let_rows(),
                builder.call(builder.field(builder.use("v"), "push"), builder.use("r")),
            ),
            # a record holding an option of an owned value: bound, moved, passed, put in a union
            "ropt": builder.sequence(builder.let("r", option_row())),
            "ropt_mv": builder.sequence(builder.let("r", option_row()), builder.let("r2", builder.use("r"))),
            "ropt_pass": builder.sequence(builder.let("r", option_row()), call("rosink", builder.use("r"))),
            "ropt_tu": builder.sequence(builder.let("u", call("u_ro", option_row()))),
            # a module-level borrow type of a plain record holding an owner (`lt.ref_type`): the whole record read
            # through it, a field of it a borrow of the owner part
            "ropt_wref": builder.sequence(
                builder.let("r", option_row()),
                builder.let("b", builder.module_builder.as_(builder.use("r"), _lower_use(builder, "ropt_ref"))),
                builder.let("bn", builder.field(builder.use("b"), "n")),
                builder.let("bo", builder.field(builder.use("b"), "o")),
            ),
            "ropt_u": builder.sequence(
                builder.let("r", option_row()), builder.let("u", call("u_ro", builder.use("r")))
            ),
            # the owned option field moved out (`move()` on the field's reference) and its payload moved into the case
            "ropt_fmv": builder.sequence(
                builder.let("r", option_row()),
                builder.match_of(
                    move_option_field(),
                    "fb",
                    None,
                    builder.entry("some", builder.sequence(builder.let("fb2", builder.use("fb")))),
                    builder.entry("none", builder.sequence()),
                ),
            ),
            # moved out in both branches
            "ropt_fmvb": builder.sequence(
                builder.let("r", option_row()),
                builder.if_else(
                    builder.equal(cell(), builder.number(base)),
                    builder.sequence(builder.let("x", move_option_field())),
                    builder.sequence(builder.let("y", move_option_field())),
                ),
            ),
            "fmv2": builder.sequence(
                builder.let("r", option_row()),
                builder.let("x", move_option_field()),
                builder.let("y", move_option_field()),
            ),
            "fmvbr1": builder.sequence(
                builder.let("r", option_row()),
                builder.if_only(
                    builder.equal(cell(), builder.number(base)), builder.sequence(builder.let("x", move_option_field()))
                ),
            ),
            "fmvw": builder.sequence(
                builder.let("r", option_row()), builder.let("x", move_option_field()), call("rosink", builder.use("r"))
            ),
            "vown": builder.sequence(let_rows(), push_row()),
            "vat": builder.sequence(let_rows(), push_row(), builder.let("k", builder.field(first_row(), "n"))),
            "vref": builder.sequence(
                let_rows(),
                push_row(),
                builder.let(
                    "b", builder.module_builder.as_(builder.field(first_row(), "a"), _lower_use(builder, "blk_ref"))
                ),
            ),
            "vset": builder.sequence(
                let_rows(), push_row(), builder.module_builder.set(first_row(), row()), check_inside(1)
            ),
            "vbind": builder.sequence(let_rows(), push_row(), builder.let("r", first_row())),
            "vmv": builder.sequence(let_rows(), push_row(), builder.let("b", builder.field(first_row(), "a"))),
            "vpop": builder.sequence(
                let_rows(),
                push_row(),
                builder.let("o", builder.call(builder.field(builder.use("v"), "pop"), builder.tuple())),
            ),
            "vrm": builder.sequence(
                let_rows(),
                push_row(),
                push_row(),
                builder.let("r", builder.call(builder.field(builder.use("v"), "remove"), builder.number(0))),
                check_inside(0),
            ),
            "retb": builder.sequence(builder.let("r", call("mkb"))),
            "retr": builder.sequence(builder.let("r", call("mkr"))),
            "lfok": builder.sequence(
                builder.let("x", block()),
                builder.let("r", call("idf", builder.use("x"))),
                builder.let("p", builder.module_builder.as_(builder.use("r"), _lower_use(builder, "blk_ref"))),
            ),
            "lftwo": builder.sequence(
                builder.let("x", block()),
                builder.let("r", call("idf", builder.use("x"))),
                builder.let("r2", call("idf", builder.use("x"))),
            ),
            "lfset": builder.sequence(
                builder.let("x", block()),
                builder.let("r", call("idf", builder.use("x"))),
                builder.module_builder.set(builder.use("x"), block()),
                builder.let("p", builder.module_builder.as_(builder.use("r"), _lower_use(builder, "blk_ref"))),
            ),
            "lftmp": builder.sequence(
                builder.let("x", block()), call("idf", builder.use("x")), call("idf", builder.use("x"))
            ),
            "lfnest": builder.sequence(
                builder.let("x", block()),
                builder.let("r", call("nestf", builder.use("x"))),
                builder.let("p", builder.module_builder.as_(builder.use("r"), _lower_use(builder, "blk_ref"))),
            ),
            "lfnest2": builder.sequence(
                builder.let("x", block()),
                builder.let("r", call("nestf", builder.use("x"))),
                builder.let("r2", call("idf", builder.use("x"))),
            ),
            "lfchain": builder.sequence(
                builder.let("x", block()),
                builder.let("r", call("idf", call("idf", builder.use("x")))),
                builder.let("r2", call("idf", builder.use("x"))),
            ),
            "lftwoin": builder.sequence(
                builder.let("x", block()),
                builder.let("y", block()),
                builder.let("r", call("twof", builder.use("x"), builder.use("y"))),
                builder.let("p", builder.module_builder.as_(builder.use("r"), _lower_use(builder, "blk_ref"))),
            ),
            "lftwoin2": builder.sequence(
                builder.let("x", block()),
                builder.let("y", block()),
                builder.let("r", call("twof", builder.use("x"), builder.use("y"))),
                builder.module_builder.set(builder.use("y"), block()),
                builder.let("p", builder.module_builder.as_(builder.use("r"), _lower_use(builder, "blk_ref"))),
            ),
            "lfrefmut": builder.sequence(builder.let("x", block()), builder.let("r", call("rmf", builder.use("x")))),
            "lfbad": builder.sequence(builder.let("x", block()), builder.let("r", call("badf", builder.use("x")))),
        }

    statements = [builder.let("fails", i32(0))]
    if error_step is not None:
        statements.append(steps(0, 1)[error_step])
    else:
        total = 0
        for number, (name, delta) in enumerate(RUN_STEPS, 1):
            statements.append(steps(total, number)[name])
            total += delta
            statements.append(builder.if_only(builder.not_(builder.equal(cell(), builder.number(total))), fail(number)))
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    builder.entry("mod", builder.use("ll")),
                    builder.entry("params", builder.tuple()),
                    builder.entry("ty", builder.use("main_fn_t")),
                    builder.entry(
                        "body", builder.stage(builder.sequence(*statements, builder.return_(builder.use("fails"))))
                    ),
                ),
            ),
        )
    )
    top.append(
        root_mode_finish(IR if error_step is not None else mode, builder, builder.use("platform"), builder.use("ll"))
    )
    return top
