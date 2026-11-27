"""owned_record_test.atz (an llvm app): composites, containers and functions over values that drop
(destructor.atz blocks over `ptr(void)`, a record `{block: block, number: i32}` holding one, a record holding two, a
union over the record, a declared record, a vec and an option of records, an owned type over the record), each step
bound in a sequence of its own and checked against the destroy count it must leave: the exit status is 0, else the
number of the first step whose count was wrong (100 + the number for a count checked inside the step). The steps:

- records: a bound record drops its field; the field read as a borrow; assigned (the old block drops at once);
  bound out of the record (moved); the record bound to another, passed by value, read from a temporary;
- the owned type over the record (`owned_row`): the same, plus `move()`, the field assigned, the value passed to an
owned   parameter; an owned type over a record with no owned field bound to another (nothing drops);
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
- a declared record (`record_declare`/`record_implementation`), a vec, an option and a union holding a record;
- an owned vec of records (values.atz's element aspect): the element read in place (a field, a borrow of the owned
  field), assigned (the old element drops at once), the owned field bound out of it (moved), popped (the option owns
  it), the first of two removed (the second shifts, nothing drops twice);
- returns: a function returning its own owned local (moved out by the return), one returning a record with an owned
  field;
- lifetime functions (lifetimes.atz's `input`/`output`/`call_of`): a result held while its owner lives, results as
  temporaries, a nested call's result returned, a result over two inputs.

ERROR_<step> builds one step that must fail to compile: an owned binding used after its move (`use_after_move`); a field
moved out twice (`field_move_twice`) or the record used whole after it (`field_move_whole_use`); a field moved out in
one branch only (`field_move_one_branch`); an owned option field moved out with `move()` twice (`option_move_twice`), in
one branch only (`option_move_one_branch`) or the record used whole after it (`option_move_whole_use`); a union used
whole after a case moved its payload out (`union_move_use`); a field taken as owned (moved out) through a whole borrow
of the record (`whole_borrow_move`) or through a borrowed record parameter (`borrowed_parameter_move`); a union's record
payload taken whole (`union_whole_borrow_move`) or its owned field taken (`union_borrow_field_move`) through a whole
borrow of the union; a temporary owned record passed directly to a parameter taking its borrow
(`temporary_to_borrow_parameter`: a borrow needs a binding); a vec element bound in place (`vec_element_bind`); lifetime
functions: two mutable results of one owner at once (`lifetime_two_mutable`), the owner reassigned while a result lives
(`lifetime_owner_set`), a local's borrow returned (`lifetime_local_returned`), a nested call's result held while the
owner is used again (`lifetime_nested_use`), one of two inputs reassigned while the result lives
(`lifetime_two_inputs_set`), a shared input as a mutable result (`lifetime_shared_as_mutable`), a call over a call's
result held while the owner is used again (`lifetime_chain_use`: the inner result's loans carry over); while a case's
payload borrow of a vec element lives: the payload taken whole (`payload_borrow_move`) or its owned field taken
(`payload_borrow_field_move`), the vec pushed to (`payload_borrow_push`), the element removed (`payload_borrow_remove`),
the vec moved away (`payload_borrow_vec_move`); a payload reached through a shared borrow of the vec assigned
(`payload_shared_set`).

A plain record has no module-level borrow type (lifetimes.atz's `ref`/`mut` are host functions; a destructor type
computes its `ref` for it), so a whole borrow of a plain record with an owned field arises only through parameters and
element views (`own_pref`, the vec steps), not through `as`.
"""

from .. import target_builder
from ..llvm.app import lifetime_function_dependencies, typed_function_dependency
from ..root_mode import APP, IR, platform_let, root_mode_finish

ERROR_STEPS = [
    "use_after_move",
    "field_move_twice",
    "field_move_whole_use",
    "field_move_one_branch",
    "union_move_use",
    "vec_element_bind",
    "lifetime_two_mutable",
    "lifetime_owner_set",
    "lifetime_local_returned",
    "lifetime_nested_use",
    "lifetime_two_inputs_set",
    "lifetime_shared_as_mutable",
    "lifetime_chain_use",
    "option_move_twice",
    "option_move_one_branch",
    "option_move_whole_use",
    "whole_borrow_move",
    "borrowed_parameter_move",
    "temporary_to_borrow_parameter",
    "union_whole_borrow_move",
    "union_borrow_field_move",
    "payload_borrow_move",
    "payload_borrow_field_move",
    "payload_borrow_push",
    "payload_borrow_remove",
    "payload_borrow_vec_move",
    "payload_shared_set",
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
    ("block_whole_borrow", 1),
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
    error_step = mode.removeprefix("error_") if mode.startswith("error_") else None
    top = []
    top.append(builder.let("llvm", builder.import_local("llvm", "llvm_ir_22.atz")))
    top.append(builder.let("llvm_module", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
    top.append(builder.let("libc", builder.import_local("libc", "libc_hosted.atz")))
    library = builder.use("llvm")
    for type_name in ["i32", "usize", "void"]:
        top.append(builder.let("type_" + type_name, builder.field(library, type_name)))
    top.append(
        builder.let("type_pointer_void", builder.call(builder.field(library, "pointer"), builder.use("type_void")))
    )
    top.append(
        builder.let("type_pointer_i32", builder.call(builder.field(library, "pointer"), builder.use("type_i32")))
    )
    top.append(builder.let("pointer_cast", builder.field(library, "pointer_cast")))
    top.append(
        builder.let(
            "main_function_type",
            builder.call(
                builder.field(library, "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple()), builder.entry("return_type", builder.use("type_i32"))
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "destroy_function_type",
            builder.call(
                builder.field(library, "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple(builder.use("type_pointer_void"))),
                    builder.entry("return_type", builder.use("type_void")),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "count",
            builder.call(
                builder.field(library, "allocation_dependency"),
                builder.record(
                    builder.entry("name", builder.string("destroy_count")),
                    builder.entry("type", builder.use("type_i32")),
                ),
            ),
        )
    )

    def cell():
        return target_builder.pointer_at(
            builder,
            target_builder.convert(
                builder,
                _lower_use(builder, "pointer_cast"),
                builder.call(_lower_use(builder, "count"), builder.tuple()),
                _lower_use(builder, "type_pointer_i32"),
            ),
            builder.number(0),
        )

    def function_dependency(name, parameters, parameter_types, result, body):
        return typed_function_dependency(builder, library, name, parameters, parameter_types, result, body)

    # a block's destroy counts and frees it
    top.append(
        function_dependency(
            "destroy",
            ["pointer"],
            ["type_pointer_void"],
            "type_void",
            builder.sequence(
                builder.module_builder.set(cell(), builder.module_builder.operator_add(cell(), builder.number(1))),
                builder.call(builder.field(_lower_use(builder, "libc"), "free"), builder.use("pointer")),
            ),
        )
    )
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")))
    top.append(
        builder.let(
            "block",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("type_pointer_void")),
                    builder.entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("destroy")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    for member in ["type", "own", "ref", "mut"]:
        top.append(builder.let("block_" + member, builder.field(builder.use("block"), member)))
    fields = builder.record(
        builder.entry("block", builder.use("block_type")), builder.entry("number", builder.use("type_i32"))
    )
    top.append(builder.let("row_type", builder.call(builder.field(library, "record"), fields)))
    top.append(
        builder.let(
            "two_block_row_type",
            builder.call(
                builder.field(library, "record"),
                builder.record(
                    builder.entry("block", builder.use("block_type")),
                    builder.entry("extra_block", builder.use("block_type")),
                    builder.entry("number", builder.use("type_i32")),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "declared_row_type", builder.call(builder.field(library, "record_declare"), builder.string("declared_row"))
        )
    )
    top.append(
        builder.call(
            builder.field(library, "record_implementation"),
            builder.record(builder.entry("record", builder.use("declared_row_type")), builder.entry("fields", fields)),
        )
    )
    top.append(builder.let("vec", builder.import_local("vec", "vec_llvm.atz")))
    top.append(builder.let("rows", builder.call(builder.field(builder.use("vec"), "type"), builder.use("row_type"))))
    top.append(builder.let("rows_new", builder.field(builder.use("rows"), "new")))
    top.append(builder.let("rows_ref", builder.field(builder.use("rows"), "ref")))
    top.append(builder.let("option", builder.import_local("option", "option_llvm.atz")))
    top.append(
        builder.let("row_option", builder.call(builder.field(builder.use("option"), "type"), builder.use("row_type")))
    )
    top.append(builder.let("row_option_some", builder.field(builder.use("row_option"), "some")))
    top.append(builder.let("union", builder.import_local("union", "union_llvm.atz")))
    top.append(
        builder.let(
            "row_union_declaration",
            builder.call(
                builder.field(builder.use("union"), "declare"),
                builder.tuple(builder.string("row"), builder.string("none")),
            ),
        )
    )
    top.append(
        builder.let(
            "row_union",
            builder.call(
                builder.field(builder.use("union"), "implement"),
                builder.record(
                    builder.entry("union", builder.field(builder.use("row_union_declaration"), "raw")),
                    builder.entry(
                        "payloads",
                        builder.record(
                            builder.entry("row", builder.use("row_type")),
                            builder.entry("none", builder.use("type_i32")),
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "row_union_row",
            builder.call(builder.field(builder.field(builder.use("row_union"), "make"), "get"), builder.string("row")),
        )
    )
    top.append(builder.let("row_union_type", builder.field(builder.use("row_union"), "type")))
    # the union's whole borrow (lifetimes.atz's `ref` over it: it reads as its tuple) and a vec of unions
    top.append(builder.let("row_union_ref", builder.field(builder.use("row_union"), "ref")))
    top.append(builder.let("row_union_mut", builder.field(builder.use("row_union"), "mut")))
    top.append(
        builder.let(
            "union_rows", builder.call(builder.field(builder.use("vec"), "type"), builder.use("row_union_type"))
        )
    )
    top.append(builder.let("union_rows_new", builder.field(builder.use("union_rows"), "new")))
    top.append(builder.let("union_rows_ref", builder.field(builder.use("union_rows"), "ref")))
    top.append(builder.let("union_rows_mut", builder.field(builder.use("union_rows"), "mut")))
    top.append(builder.let("union_rows_type", builder.field(builder.use("union_rows"), "type")))
    # a record holding the union (its field matched in place) and a vec of such records
    top.append(
        builder.let(
            "union_record_type",
            builder.call(
                builder.field(library, "record"),
                builder.record(
                    builder.entry("union", builder.use("row_union_type")),
                    builder.entry("number", builder.use("type_i32")),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "union_records", builder.call(builder.field(builder.use("vec"), "type"), builder.use("union_record_type"))
        )
    )
    top.append(builder.let("union_records_new", builder.field(builder.use("union_records"), "new")))
    top.append(
        builder.let(
            "block_union_declaration",
            builder.call(
                builder.field(builder.use("union"), "declare"),
                builder.tuple(builder.string("extra_block"), builder.string("number")),
            ),
        )
    )
    top.append(
        builder.let(
            "block_union",
            builder.call(
                builder.field(builder.use("union"), "implement"),
                builder.record(
                    builder.entry("union", builder.field(builder.use("block_union_declaration"), "raw")),
                    builder.entry(
                        "payloads",
                        builder.record(
                            builder.entry("extra_block", builder.use("block_type")),
                            builder.entry("number", builder.field(library, "unit")),
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "block_union_block",
            builder.call(
                builder.field(builder.field(builder.use("block_union"), "make"), "get"), builder.string("extra_block")
            ),
        )
    )
    # a union holding the union over the record (nested owned unions), and its whole borrow
    top.append(
        builder.let(
            "nested_union_declaration",
            builder.call(
                builder.field(builder.use("union"), "declare"),
                builder.tuple(builder.string("union"), builder.string("none")),
            ),
        )
    )
    top.append(
        builder.let(
            "nested_union",
            builder.call(
                builder.field(builder.use("union"), "implement"),
                builder.record(
                    builder.entry("union", builder.field(builder.use("nested_union_declaration"), "raw")),
                    builder.entry(
                        "payloads",
                        builder.record(
                            builder.entry("union", builder.use("row_union_type")),
                            builder.entry("none", builder.field(library, "unit")),
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "nested_union_union",
            builder.call(
                builder.field(builder.field(builder.use("nested_union"), "make"), "get"), builder.string("union")
            ),
        )
    )
    top.append(builder.let("nested_union_ref", builder.field(builder.use("nested_union"), "ref")))
    # a record holding an option of an owned block, and a union over it
    top.append(
        builder.let(
            "block_option", builder.call(builder.field(builder.use("option"), "type"), builder.use("block_type"))
        )
    )
    top.append(builder.let("block_option_some", builder.field(builder.use("block_option"), "some")))
    top.append(
        builder.let(
            "option_row_type",
            builder.call(
                builder.field(library, "record"),
                builder.record(
                    builder.entry("option", builder.field(builder.use("block_option"), "type")),
                    builder.entry("number", builder.use("type_i32")),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "option_union_declaration",
            builder.call(
                builder.field(builder.use("union"), "declare"),
                builder.tuple(builder.string("option_row"), builder.string("none")),
            ),
        )
    )
    top.append(
        builder.let(
            "option_union",
            builder.call(
                builder.field(builder.use("union"), "implement"),
                builder.record(
                    builder.entry("union", builder.field(builder.use("option_union_declaration"), "raw")),
                    builder.entry(
                        "payloads",
                        builder.record(
                            builder.entry("option_row", builder.use("option_row_type")),
                            builder.entry("none", builder.field(library, "unit")),
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "option_union_row",
            builder.call(
                builder.field(builder.field(builder.use("option_union"), "make"), "get"), builder.string("option_row")
            ),
        )
    )
    top.append(function_dependency("union_sink", ["parameter"], ["row_union_type"], "type_void", builder.sequence()))
    top.append(
        function_dependency("union_rows_sink", ["parameter"], ["union_rows_type"], "type_void", builder.sequence())
    )
    top.append(function_dependency("sink", ["parameter"], ["row_type"], "type_void", builder.sequence()))
    top.append(
        function_dependency("option_row_sink", ["parameter"], ["option_row_type"], "type_void", builder.sequence())
    )
    top.append(
        function_dependency(
            "take_block",
            ["parameter"],
            ["row_type"],
            "type_void",
            builder.sequence(builder.let("taken_block", builder.field(builder.use("parameter"), "block"))),
        )
    )
    top.append(function_dependency("block_sink", ["parameter"], ["block_type"], "type_void", builder.sequence()))
    top.append(
        builder.let(
            "owned_row",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("row_type")),
                    builder.entry(
                        "destroy", builder.stage(builder.call(builder.lower(builder.use("sink")), builder.use("self")))
                    ),
                ),
            ),
        )
    )
    for member in ["type", "own", "ref", "mut"]:
        top.append(builder.let("owned_row_" + member, builder.field(builder.use("owned_row"), member)))
    top.append(
        function_dependency("two_block_sink", ["parameter"], ["two_block_row_type"], "type_void", builder.sequence())
    )
    top.append(
        builder.let(
            "plain_row_type",
            builder.call(
                builder.field(library, "record"), builder.record(builder.entry("number", builder.use("type_i32")))
            ),
        )
    )
    top.append(function_dependency("plain_sink", ["parameter"], ["plain_row_type"], "type_void", builder.sequence()))
    top.append(
        builder.let(
            "owned_plain_row",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("plain_row_type")),
                    builder.entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("plain_sink")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    for member in ["type", "own"]:
        top.append(builder.let("owned_plain_row_" + member, builder.field(builder.use("owned_plain_row"), member)))
    top.append(function_dependency("owned_sink", ["parameter"], ["owned_row_type"], "type_void", builder.sequence()))
    top.append(
        function_dependency(
            "owned_borrow_sink",
            ["parameter"],
            ["owned_row_ref"],
            "type_void",
            builder.sequence(
                builder.let("read_number", builder.field(builder.use("parameter"), "number")),
                builder.let(
                    "taken_block",
                    builder.module_builder.as_(
                        builder.field(builder.use("parameter"), "block"), _lower_use(builder, "block_ref")
                    ),
                ),
            ),
        )
    )
    if error_step == "borrowed_parameter_move":
        # a field taken as owned through a borrowed record parameter
        top.append(
            function_dependency(
                "parameter_move",
                ["parameter"],
                ["owned_row_ref"],
                "type_void",
                builder.sequence(
                    builder.let(
                        "owner",
                        builder.module_builder.as_(
                            builder.field(builder.use("parameter"), "block"), _lower_use(builder, "block_type")
                        ),
                    )
                ),
            )
        )

    def number_one():
        return builder.module_builder.as_(builder.number(1), _lower_use(builder, "type_i32"))

    def made(name):
        """A value of the factory function `name` (a call with no arguments)."""
        return builder.call(_lower_use(builder, name), builder.tuple())

    # The values the steps build, each by a function defined once: `make_block` returns its own owned local (the
    # return moves it out), `make_row` a record with an owned field bound and returned; the others return their
    # value as it is built.
    top.append(
        function_dependency(
            "make_block",
            [],
            [],
            "block_type",
            builder.sequence(
                builder.let(
                    "borrow",
                    builder.module_builder.as_(
                        builder.call(builder.field(_lower_use(builder, "libc"), "malloc"), builder.number(16)),
                        _lower_use(builder, "block_own"),
                    ),
                ),
                builder.return_(builder.use("borrow")),
            ),
        )
    )

    def block():
        return made("make_block")

    def row_literal(type_name):
        return builder.module_builder.as_(
            builder.record(builder.entry("block", block()), builder.entry("number", number_one())),
            _lower_use(builder, type_name),
        )

    top.append(
        function_dependency(
            "make_row",
            [],
            [],
            "row_type",
            builder.sequence(
                builder.let("row_value", row_literal("row_type")), builder.return_(builder.use("row_value"))
            ),
        )
    )
    top.append(
        function_dependency(
            "make_owned_row",
            [],
            [],
            "owned_row_type",
            builder.sequence(builder.return_(row_literal("owned_row_own"))),
        )
    )
    top.append(
        function_dependency(
            "make_two_block_row",
            [],
            [],
            "two_block_row_type",
            builder.sequence(
                builder.return_(
                    builder.module_builder.as_(
                        builder.record(
                            builder.entry("block", block()),
                            builder.entry("number", number_one()),
                            builder.entry("extra_block", block()),
                        ),
                        _lower_use(builder, "two_block_row_type"),
                    )
                )
            ),
        )
    )
    top.append(
        function_dependency(
            "make_option_row",
            [],
            [],
            "option_row_type",
            builder.sequence(
                builder.return_(
                    builder.module_builder.as_(
                        builder.record(
                            builder.entry("option", builder.call(_lower_use(builder, "block_option_some"), block())),
                            builder.entry("number", number_one()),
                        ),
                        _lower_use(builder, "option_row_type"),
                    )
                )
            ),
        )
    )

    def row(type_name="row_type"):
        if type_name == "row_type":
            return made("make_row")
        if type_name == "owned_row_own":
            return made("make_owned_row")
        return row_literal(type_name)

    def row2():
        return made("make_two_block_row")

    top.append(
        function_dependency(
            "make_union_record",
            [],
            [],
            "union_record_type",
            builder.sequence(
                builder.return_(
                    builder.module_builder.as_(
                        builder.record(
                            builder.entry("union", builder.call(_lower_use(builder, "row_union_row"), row())),
                            builder.entry(
                                "number", builder.module_builder.as_(builder.number(2), _lower_use(builder, "type_i32"))
                            ),
                        ),
                        _lower_use(builder, "union_record_type"),
                    )
                )
            ),
        )
    )
    # a step's destroy count check: `fails_before` as it is when it is set or the count is `expected`, else `code`
    top.append(
        function_dependency(
            "count_check",
            ["fails_before", "expected", "code"],
            ["type_i32", "type_i32", "type_i32"],
            "type_i32",
            builder.sequence(
                builder.return_(
                    builder.if_else(
                        builder.equal(
                            builder.use("fails_before"),
                            builder.module_builder.as_(builder.number(0), _lower_use(builder, "type_i32")),
                        ),
                        builder.if_else(
                            builder.equal(cell(), builder.use("expected")),
                            builder.use("fails_before"),
                            builder.use("code"),
                        ),
                        builder.use("fails_before"),
                    )
                )
            ),
        )
    )
    # lifetime functions (lifetimes.atz)
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes_sys.atz")))
    top.append(
        builder.let(
            "option_row_ref",
            builder.call(builder.field(builder.use("lifetimes"), "ref_type"), builder.use("option_row_type")),
        )
    )
    top.append(
        builder.let(
            "union_record_ref",
            builder.call(builder.field(builder.use("lifetimes"), "ref_type"), builder.use("union_record_type")),
        )
    )
    # a borrow type over the plain record holding an owned option field

    def lifetime_function(name, parameters, types, result, body):
        """A lifetime function `name`: each borrow parameter an input at its own level, the result the output."""
        top.extend(
            lifetime_function_dependencies(
                builder, library, builder.use("lifetimes"), name, parameters, types, result, body
            )
        )

    # `identity(borrow: mut block) -> mut block` returns its parameter; `nested` returns a call's result over its
    # parameter (Rust's `fn nested<'a>(b: &'a mut B) -> &'a mut B { identity(b) }`); `either` returns either of two
    # inputs
    lifetime_function(
        "identity", ["borrow"], ["block_mut"], "block_mut", builder.sequence(builder.return_(builder.use("borrow")))
    )
    lifetime_function(
        "nested",
        ["borrow"],
        ["block_mut"],
        "block_mut",
        builder.sequence(builder.return_(builder.call(_lower_use(builder, "identity"), builder.use("borrow")))),
    )
    lifetime_function(
        "either",
        ["borrow", "second"],
        ["block_mut", "block_mut"],
        "block_mut",
        builder.sequence(
            builder.return_(
                builder.if_else(builder.equal(cell(), builder.number(0)), builder.use("borrow"), builder.use("second"))
            )
        ),
    )
    if error_step == "lifetime_local_returned":
        # a local's borrow returned
        lifetime_function(
            "bad_local",
            ["borrow"],
            ["block_mut"],
            "block_mut",
            builder.sequence(
                builder.let("other_owner", block()),
                builder.return_(
                    builder.module_builder.as_(builder.use("other_owner"), _lower_use(builder, "block_mut"))
                ),
            ),
        )
    if error_step == "lifetime_shared_as_mutable":
        # a shared input as a mutable result
        lifetime_function(
            "shared_as_mut",
            ["borrow"],
            ["block_ref"],
            "block_mut",
            builder.sequence(builder.return_(builder.use("borrow"))),
        )

    def let_rows():
        return builder.let("rows_value", builder.call(_lower_use(builder, "rows_new"), builder.tuple()))

    def move_option_field():
        return builder.call(builder.field(builder.field(builder.use("row_value"), "option"), "move"), builder.tuple())

    def option_row():
        return made("make_option_row")

    def push_row():
        return builder.call(builder.field(builder.use("rows_value"), "push"), row())

    def first_row():
        return builder.call(
            builder.field(builder.use("rows_value"), "at"),
            builder.module_builder.as_(builder.number(0), _lower_use(builder, "type_usize")),
        )

    def let_union_rows():
        return builder.let("rows_value", builder.call(_lower_use(builder, "union_rows_new"), builder.tuple()))

    def push_union_row():
        return builder.call(
            builder.field(builder.use("rows_value"), "push"), builder.call(_lower_use(builder, "row_union_row"), row())
        )

    def first_element(vector):
        return builder.call(
            builder.field(vector, "at"),
            builder.module_builder.as_(builder.number(0), _lower_use(builder, "type_usize")),
        )

    def i32(number):
        return builder.module_builder.as_(builder.number(number), _lower_use(builder, "type_i32"))

    def fail(code):
        return builder.if_only(
            builder.equal(builder.use("fails"), i32(0)), builder.module_builder.set(builder.use("fails"), i32(code))
        )

    def call(name, *arguments):
        return builder.call(
            _lower_use(builder, name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def count_checked(expected, code):
        """Statement: `fails` set to `code` unless it is set already or the destroy count is `expected`."""
        return builder.module_builder.set(
            builder.use("fails"), call("count_check", builder.use("fails"), i32(expected), i32(code))
        )

    def match_row(union, arm):
        return builder.match_of(union, "it", None, builder.entry("row", arm), builder.entry("none", builder.sequence()))

    def union_record():
        return made("make_union_record")

    def row_number_is(union, expected, code):
        """Statement: `fail(code)` unless the row payload of the union `union` holds `number == expected`."""
        return match_row(
            union,
            builder.if_only(
                builder.not_(builder.equal(builder.field(builder.use("it"), "number"), i32(expected))), fail(code)
            ),
        )

    def steps(base, number):
        """The steps: `base` the destroy count before the step, `number` its number (for a count checked inside)."""

        def check_inside(added):
            return count_checked(base + added, 100 + number)

        return {
            "s1": builder.sequence(builder.let("row_value", row())),
            "s2": builder.sequence(
                builder.let("row_value", row()),
                builder.let(
                    "borrow",
                    builder.module_builder.as_(
                        builder.field(builder.use("row_value"), "block"), _lower_use(builder, "block_ref")
                    ),
                ),
            ),
            "s3": builder.sequence(
                builder.let("row_value", row()),
                builder.module_builder.set(builder.field(builder.use("row_value"), "block"), block()),
                check_inside(1),
            ),
            "bind": builder.sequence(
                builder.let("row_value", row()), builder.let("borrow", builder.field(builder.use("row_value"), "block"))
            ),
            "mv": builder.sequence(
                builder.let("row_value", row()), builder.let("second_row", builder.use("row_value"))
            ),
            "pass": builder.sequence(builder.let("row_value", row()), call("sink", builder.use("row_value"))),
            "tmp": builder.sequence(builder.let("number_read", builder.field(row(), "number"))),
            "own": builder.sequence(builder.let("row_value", row("owned_row_own"))),
            "own_ref": builder.sequence(
                builder.let("row_value", row("owned_row_own")),
                builder.let(
                    "borrow",
                    builder.module_builder.as_(
                        builder.field(builder.use("row_value"), "block"), _lower_use(builder, "block_ref")
                    ),
                ),
            ),
            "own_wref": builder.sequence(
                builder.let("row_value", row("owned_row_own")),
                builder.let(
                    "borrow", builder.module_builder.as_(builder.use("row_value"), _lower_use(builder, "owned_row_ref"))
                ),
                builder.let("number_read", builder.field(builder.use("borrow"), "number")),
                builder.let(
                    "borrowed_block",
                    builder.module_builder.as_(
                        builder.field(builder.use("borrow"), "block"), _lower_use(builder, "block_ref")
                    ),
                ),
                builder.let("bound_block", builder.field(builder.use("borrow"), "block")),
                builder.let("second_number", builder.field(builder.use("row_value"), "number")),
            ),
            "own_pref": builder.sequence(
                builder.let("row_value", row("owned_row_own")),
                call("owned_borrow_sink", builder.use("row_value")),
                builder.let("second_number", builder.field(builder.use("row_value"), "number")),
            ),
            "own_prefb": builder.sequence(
                builder.let("row_value", row("owned_row_own")),
                builder.let(
                    "borrow", builder.module_builder.as_(builder.use("row_value"), _lower_use(builder, "owned_row_ref"))
                ),
                call("owned_borrow_sink", builder.use("borrow")),
                builder.let("second_number", builder.field(builder.use("row_value"), "number")),
            ),
            # a mutable whole borrow: a field read and assigned through it (the old block drops at once), a field
            # borrowed through it, the record read after
            "own_wmut": builder.sequence(
                builder.let("row_value", row("owned_row_own")),
                builder.sequence(
                    builder.let(
                        "borrow",
                        builder.module_builder.as_(builder.use("row_value"), _lower_use(builder, "owned_row_mut")),
                    ),
                    builder.let("number_read", builder.field(builder.use("borrow"), "number")),
                    builder.module_builder.set(builder.field(builder.use("borrow"), "block"), block()),
                    check_inside(1),
                    builder.let(
                        "borrowed_block",
                        builder.module_builder.as_(
                            builder.field(builder.use("borrow"), "block"), _lower_use(builder, "block_ref")
                        ),
                    ),
                ),
                builder.let("second_number", builder.field(builder.use("row_value"), "number")),
            ),
            # the whole record assigned through a mutable whole borrow (the old record drops at once)
            "own_wmset": builder.sequence(
                builder.let("row_value", row("owned_row_own")),
                builder.sequence(
                    builder.let(
                        "borrow",
                        builder.module_builder.as_(builder.use("row_value"), _lower_use(builder, "owned_row_mut")),
                    ),
                    builder.module_builder.set(builder.use("borrow"), row("owned_row_own")),
                    check_inside(1),
                ),
                builder.let("second_number", builder.field(builder.use("row_value"), "number")),
            ),
            # a temporary owned record passed directly to a parameter taking its borrow: refused (a borrow needs a
            # binding, or the owner moves into an owned parameter)
            "temporary_to_borrow_parameter": builder.sequence(call("owned_borrow_sink", row("owned_row_own"))),
            "borrowed_parameter_move": builder.sequence(
                builder.let("row_value", row("owned_row_own")), call("parameter_move", builder.use("row_value"))
            ),
            "whole_borrow_move": builder.sequence(
                builder.let("row_value", row("owned_row_own")),
                builder.let(
                    "borrow", builder.module_builder.as_(builder.use("row_value"), _lower_use(builder, "owned_row_ref"))
                ),
                builder.let(
                    "owner",
                    builder.module_builder.as_(
                        builder.field(builder.use("borrow"), "block"), _lower_use(builder, "block_type")
                    ),
                ),
            ),
            "vwref": builder.sequence(
                let_rows(),
                push_row(),
                builder.let(
                    "borrow", builder.module_builder.as_(builder.use("rows_value"), _lower_use(builder, "rows_ref"))
                ),
            ),
            "block_whole_borrow": builder.sequence(
                builder.let("owner", block()),
                builder.let(
                    "reborrow", builder.module_builder.as_(builder.use("owner"), _lower_use(builder, "block_ref"))
                ),
                builder.let(
                    "second_reborrow",
                    builder.module_builder.as_(builder.use("owner"), _lower_use(builder, "block_ref")),
                ),
            ),
            "own_bind": builder.sequence(
                builder.let("row_value", row("owned_row_own")),
                builder.let("borrow", builder.field(builder.use("row_value"), "block")),
            ),
            "own_mv": builder.sequence(
                builder.let("row_value", row("owned_row_own")), builder.let("second_row", builder.use("row_value"))
            ),
            "own_pass": builder.sequence(
                builder.let("row_value", row("owned_row_own")), call("owned_sink", builder.use("row_value"))
            ),
            "oprec_mv": builder.sequence(
                builder.let(
                    "row_value",
                    builder.module_builder.as_(
                        builder.record(builder.entry("number", i32(1))), _lower_use(builder, "owned_plain_row_own")
                    ),
                ),
                builder.let("second_row", builder.use("row_value")),
            ),
            "own_move": builder.sequence(
                builder.let("row_value", row("owned_row_own")),
                builder.let(
                    "second_row", builder.call(builder.field(builder.use("row_value"), "move"), builder.tuple())
                ),
            ),
            "own_set": builder.sequence(
                builder.let("row_value", row("owned_row_own")),
                builder.module_builder.set(builder.field(builder.use("row_value"), "block"), block()),
                check_inside(1),
            ),
            "omv": builder.sequence(
                builder.let("borrow", block()), builder.let("second_borrow", builder.use("borrow"))
            ),
            "opass": builder.sequence(builder.let("borrow", block()), call("block_sink", builder.use("borrow"))),
            "use_after_move": builder.sequence(
                builder.let("borrow", block()),
                builder.let("second_borrow", builder.use("borrow")),
                builder.let("third_borrow", builder.use("borrow")),
            ),
            "field_move_twice": builder.sequence(
                builder.let("row_value", row()),
                builder.let("borrow", builder.field(builder.use("row_value"), "block")),
                builder.let("moved_block", builder.field(builder.use("row_value"), "block")),
            ),
            "field_move_whole_use": builder.sequence(
                builder.let("row_value", row()),
                builder.let("borrow", builder.field(builder.use("row_value"), "block")),
                call("sink", builder.use("row_value")),
            ),
            "field_move_one_branch": builder.sequence(
                builder.let("row_value", row()),
                builder.if_only(
                    builder.equal(cell(), builder.number(base)),
                    builder.sequence(builder.let("borrow", builder.field(builder.use("row_value"), "block"))),
                ),
            ),
            "br2": builder.sequence(
                builder.let("row_value", row()),
                builder.if_else(
                    builder.equal(cell(), builder.number(base)),
                    builder.sequence(builder.let("borrow", builder.field(builder.use("row_value"), "block"))),
                    builder.sequence(builder.let("moved_block", builder.field(builder.use("row_value"), "block"))),
                ),
            ),
            "revive": builder.sequence(
                builder.let("row_value", row()),
                builder.let("borrow", builder.field(builder.use("row_value"), "block")),
                builder.module_builder.set(builder.field(builder.use("row_value"), "block"), block()),
            ),
            "param": builder.sequence(call("take_block", row())),
            "setw": builder.sequence(
                builder.let("row_value", row()),
                builder.module_builder.set(builder.use("row_value"), row()),
                check_inside(1),
            ),
            "two_mv": builder.sequence(
                builder.let("row_value", row2()), builder.let("second_row", builder.use("row_value"))
            ),
            "two_pass": builder.sequence(
                builder.let("row_value", row2()), call("two_block_sink", builder.use("row_value"))
            ),
            "um": builder.sequence(
                builder.let("union_value", call("row_union_row", row())),
                match_row(builder.use("union_value"), builder.sequence(builder.let("row_reborrow", builder.use("it")))),
            ),
            "uset": builder.sequence(
                builder.let("union_value", call("row_union_row", row())),
                builder.module_builder.set(builder.use("union_value"), call("row_union_row", row())),
                check_inside(1),
            ),
            "upass": builder.sequence(
                builder.let("union_value", call("row_union_row", row())), call("union_sink", builder.use("union_value"))
            ),
            "uleft": builder.sequence(
                builder.let("union_value", call("row_union_row", row())),
                match_row(builder.use("union_value"), builder.sequence()),
            ),
            "utmp": builder.sequence(
                match_row(
                    call("row_union_row", row()), builder.sequence(builder.let("row_reborrow", builder.use("it")))
                )
            ),
            "union_move_use": builder.sequence(
                builder.let("union_value", call("row_union_row", row())),
                match_row(builder.use("union_value"), builder.sequence(builder.let("row_reborrow", builder.use("it")))),
                call("union_sink", builder.use("union_value")),
            ),
            "ubm": builder.sequence(
                builder.let("union_value", call("block_union_block", block())),
                builder.match_of(
                    builder.use("union_value"),
                    "it",
                    None,
                    builder.entry("extra_block", builder.sequence(builder.let("row_reborrow", builder.use("it")))),
                    builder.entry("number", builder.sequence()),
                ),
            ),
            "ubv": builder.sequence(
                builder.let("union_value", call("block_union_block", block())),
                builder.let(
                    "temporary",
                    builder.match_of(
                        builder.use("union_value"),
                        "it",
                        None,
                        builder.entry("extra_block", i32(1)),
                        builder.entry("number", i32(0)),
                    ),
                ),
            ),
            # a union holding a record borrowed whole, matched through the borrow: the payload is a reference derived
            # from it (a field read, a field borrowed), the union read after
            "uwref": builder.sequence(
                builder.let("union_value", call("row_union_row", row())),
                builder.sequence(
                    builder.let(
                        "borrow",
                        builder.module_builder.as_(builder.use("union_value"), _lower_use(builder, "row_union_ref")),
                    ),
                    match_row(
                        builder.use("borrow"),
                        builder.sequence(
                            builder.let("number_read", builder.field(builder.use("it"), "number")),
                            builder.let(
                                "borrowed_block",
                                builder.module_builder.as_(
                                    builder.field(builder.use("it"), "block"), _lower_use(builder, "block_ref")
                                ),
                            ),
                        ),
                    ),
                ),
                match_row(builder.use("union_value"), builder.sequence()),
            ),
            # a union matched through a mutable whole borrow: the payload's plain field assigned, its owned field
            # replaced (the old block destroyed at once), in place: the union read after holds the new values
            "uwmut": builder.sequence(
                builder.let("union_value", call("row_union_row", row())),
                builder.sequence(
                    builder.let(
                        "borrow",
                        builder.module_builder.as_(builder.use("union_value"), _lower_use(builder, "row_union_mut")),
                    ),
                    match_row(
                        builder.use("borrow"),
                        builder.module_builder.set(
                            builder.field(builder.use("it"), "number"),
                            builder.module_builder.as_(builder.number(7), _lower_use(builder, "type_i32")),
                        ),
                    ),
                ),
                match_row(
                    builder.use("union_value"),
                    builder.sequence(builder.let("number_read", builder.field(builder.use("it"), "number"))),
                ),
            ),
            "uwmut_own": builder.sequence(
                builder.let("union_value", call("row_union_row", row())),
                builder.sequence(
                    builder.let(
                        "borrow",
                        builder.module_builder.as_(builder.use("union_value"), _lower_use(builder, "row_union_mut")),
                    ),
                    match_row(
                        builder.use("borrow"),
                        builder.sequence(
                            builder.module_builder.set(builder.field(builder.use("it"), "block"), block()),
                            check_inside(1),
                        ),
                    ),
                ),
                match_row(builder.use("union_value"), builder.sequence()),
            ),
            # the payload taken whole (`union_whole_borrow_move`) or its owned field taken (`union_borrow_field_move`)
            # through the borrow: refused
            "union_whole_borrow_move": builder.sequence(
                builder.let("union_value", call("row_union_row", row())),
                builder.let(
                    "borrow",
                    builder.module_builder.as_(builder.use("union_value"), _lower_use(builder, "row_union_ref")),
                ),
                match_row(
                    builder.use("borrow"),
                    builder.sequence(
                        builder.let(
                            "owner", builder.module_builder.as_(builder.use("it"), _lower_use(builder, "row_type"))
                        )
                    ),
                ),
            ),
            "union_borrow_field_move": builder.sequence(
                builder.let("union_value", call("row_union_row", row())),
                builder.let(
                    "borrow",
                    builder.module_builder.as_(builder.use("union_value"), _lower_use(builder, "row_union_ref")),
                ),
                match_row(
                    builder.use("borrow"),
                    builder.sequence(
                        builder.let(
                            "owner",
                            builder.module_builder.as_(
                                builder.field(builder.use("it"), "block"), _lower_use(builder, "block_type")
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
                    "borrow",
                    builder.module_builder.as_(
                        first_element(builder.use("rows_value")), _lower_use(builder, "row_union_ref")
                    ),
                ),
                match_row(
                    builder.use("borrow"),
                    builder.sequence(builder.let("number_read", builder.field(builder.use("it"), "number"))),
                ),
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
                    first_element(builder.use("rows_value")),
                    builder.sequence(
                        builder.module_builder.set(builder.field(builder.use("it"), "number"), i32(5)),
                        builder.module_builder.set(builder.field(builder.use("it"), "block"), block()),
                        check_inside(1),
                    ),
                ),
                row_number_is(first_element(builder.use("rows_value")), 5, 200 + number),
            ),
            "upref": builder.sequence(
                let_union_rows(),
                push_union_row(),
                builder.let(
                    "row_element",
                    builder.module_builder.as_(builder.use("rows_value"), _lower_use(builder, "union_rows_ref")),
                ),
                match_row(
                    first_element(builder.use("row_element")),
                    builder.sequence(
                        builder.let("number_read", builder.field(builder.use("it"), "number")),
                        builder.let(
                            "borrowed_block",
                            builder.module_builder.as_(
                                builder.field(builder.use("it"), "block"), _lower_use(builder, "block_ref")
                            ),
                        ),
                    ),
                ),
            ),
            "upwmut": builder.sequence(
                let_union_rows(),
                push_union_row(),
                builder.sequence(
                    builder.let(
                        "moved_rows",
                        builder.module_builder.as_(builder.use("rows_value"), _lower_use(builder, "union_rows_mut")),
                    ),
                    match_row(
                        first_element(builder.use("moved_rows")),
                        builder.module_builder.set(builder.field(builder.use("it"), "number"), i32(6)),
                    ),
                ),
                row_number_is(first_element(builder.use("rows_value")), 6, 200 + number),
            ),
            "upafter": builder.sequence(
                let_union_rows(),
                push_union_row(),
                match_row(
                    first_element(builder.use("rows_value")),
                    builder.sequence(builder.let("number_read", builder.field(builder.use("it"), "number"))),
                ),
                push_union_row(),
            ),
            # a record's union field matched in place through a borrow of the record, and through a vec element
            # holding the record: the payload's field assigned there, read back
            "uprf": builder.sequence(
                builder.let("row_value", union_record()),
                builder.sequence(
                    builder.let(
                        "row_borrow",
                        builder.module_builder.as_(builder.use("row_value"), _lower_use(builder, "union_record_ref")),
                    ),
                    match_row(
                        builder.field(builder.use("row_borrow"), "union"),
                        builder.sequence(builder.let("number_read", builder.field(builder.use("it"), "number"))),
                    ),
                ),
            ),
            "upvrf": builder.sequence(
                builder.let("rows_value", builder.call(_lower_use(builder, "union_records_new"), builder.tuple())),
                builder.call(builder.field(builder.use("rows_value"), "push"), union_record()),
                match_row(
                    builder.field(first_element(builder.use("rows_value")), "union"),
                    builder.module_builder.set(builder.field(builder.use("it"), "number"), i32(8)),
                ),
                row_number_is(builder.field(first_element(builder.use("rows_value")), "union"), 8, 200 + number),
            ),
            # refused while a case's payload borrow of a vec element lives: the payload taken whole
            # (`payload_borrow_move`) or its owned field taken (`payload_borrow_field_move`), the vec pushed to
            # (`payload_borrow_push`), the element removed (`payload_borrow_remove`), the vec moved away
            # (`payload_borrow_vec_move`: the borrow would outlive it); and a payload reached through a shared borrow of
            # the vec assigned (`payload_shared_set`)
            "payload_borrow_move": builder.sequence(
                let_union_rows(),
                push_union_row(),
                match_row(
                    first_element(builder.use("rows_value")),
                    builder.sequence(
                        builder.let(
                            "owner", builder.module_builder.as_(builder.use("it"), _lower_use(builder, "row_type"))
                        )
                    ),
                ),
            ),
            "payload_borrow_field_move": builder.sequence(
                let_union_rows(),
                push_union_row(),
                match_row(
                    first_element(builder.use("rows_value")),
                    builder.sequence(
                        builder.let(
                            "owner",
                            builder.module_builder.as_(
                                builder.field(builder.use("it"), "block"), _lower_use(builder, "block_type")
                            ),
                        )
                    ),
                ),
            ),
            "payload_borrow_push": builder.sequence(
                let_union_rows(),
                push_union_row(),
                match_row(
                    first_element(builder.use("rows_value")),
                    builder.sequence(
                        push_union_row(), builder.let("number_read", builder.field(builder.use("it"), "number"))
                    ),
                ),
            ),
            "payload_borrow_remove": builder.sequence(
                let_union_rows(),
                push_union_row(),
                match_row(
                    first_element(builder.use("rows_value")),
                    builder.sequence(
                        builder.let(
                            "option_value",
                            builder.call(
                                builder.field(builder.use("rows_value"), "remove"),
                                builder.module_builder.as_(builder.number(0), _lower_use(builder, "type_usize")),
                            ),
                        ),
                        builder.let("number_read", builder.field(builder.use("it"), "number")),
                    ),
                ),
            ),
            "payload_borrow_vec_move": builder.sequence(
                let_union_rows(),
                push_union_row(),
                match_row(
                    first_element(builder.use("rows_value")),
                    builder.sequence(
                        call("union_rows_sink", builder.use("rows_value")),
                        builder.let("number_read", builder.field(builder.use("it"), "number")),
                    ),
                ),
            ),
            "payload_shared_set": builder.sequence(
                let_union_rows(),
                push_union_row(),
                builder.let(
                    "row_element",
                    builder.module_builder.as_(builder.use("rows_value"), _lower_use(builder, "union_rows_ref")),
                ),
                match_row(
                    first_element(builder.use("row_element")),
                    builder.module_builder.set(builder.field(builder.use("it"), "number"), i32(5)),
                ),
            ),
            # a union holding an owned union borrowed whole, matched through the borrow and the payload (a reference
            # derived from it) matched again, as it is and cast to the inner union's borrow; the union read after
            "uuwref": builder.sequence(
                builder.let("union_value", call("nested_union_union", call("row_union_row", row()))),
                builder.sequence(
                    builder.let(
                        "borrow",
                        builder.module_builder.as_(builder.use("union_value"), _lower_use(builder, "nested_union_ref")),
                    ),
                    builder.match_of(
                        builder.use("borrow"),
                        "option_payload",
                        None,
                        builder.entry(
                            "union",
                            match_row(
                                builder.use("option_payload"),
                                builder.sequence(
                                    builder.let("number_read", builder.field(builder.use("it"), "number"))
                                ),
                            ),
                        ),
                        builder.entry("none", builder.sequence()),
                    ),
                ),
                builder.match_of(
                    builder.use("union_value"),
                    "option_payload",
                    None,
                    builder.entry("union", builder.sequence()),
                    builder.entry("none", builder.sequence()),
                ),
            ),
            "uuwref_as": builder.sequence(
                builder.let("union_value", call("nested_union_union", call("row_union_row", row()))),
                builder.sequence(
                    builder.let(
                        "borrow",
                        builder.module_builder.as_(builder.use("union_value"), _lower_use(builder, "nested_union_ref")),
                    ),
                    builder.match_of(
                        builder.use("borrow"),
                        "option_payload",
                        None,
                        builder.entry(
                            "union",
                            match_row(
                                builder.module_builder.as_(
                                    builder.use("option_payload"), _lower_use(builder, "row_union_ref")
                                ),
                                builder.sequence(
                                    builder.let("number_read", builder.field(builder.use("it"), "number"))
                                ),
                            ),
                        ),
                        builder.entry("none", builder.sequence()),
                    ),
                ),
                builder.match_of(
                    builder.use("union_value"),
                    "option_payload",
                    None,
                    builder.entry("union", builder.sequence()),
                    builder.entry("none", builder.sequence()),
                ),
            ),
            "vuwref": builder.sequence(
                let_union_rows(),
                push_union_row(),
                builder.let(
                    "row_element",
                    builder.module_builder.as_(builder.use("rows_value"), _lower_use(builder, "union_rows_ref")),
                ),
                builder.let(
                    "borrow",
                    builder.module_builder.as_(
                        first_element(builder.use("row_element")), _lower_use(builder, "row_union_ref")
                    ),
                ),
                match_row(
                    builder.use("borrow"),
                    builder.sequence(builder.let("number_read", builder.field(builder.use("it"), "number"))),
                ),
            ),
            "decl": builder.sequence(builder.let("row_value", row("declared_row_type"))),
            "vec": builder.sequence(builder.let("rows_value", call("rows_new")), push_row()),
            "opt": builder.sequence(builder.let("option_value", call("row_option_some", row()))),
            "union": builder.sequence(builder.let("union_value", call("row_union_row", row()))),
            # a bound record with an owned field moved into a union, an option and a vec
            "ubound": builder.sequence(
                builder.let("row_value", row()),
                builder.let("union_value", call("row_union_row", builder.use("row_value"))),
            ),
            "obound": builder.sequence(
                builder.let("row_value", row()),
                builder.let("option_value", call("row_option_some", builder.use("row_value"))),
            ),
            "vbound": builder.sequence(
                builder.let("row_value", row()),
                let_rows(),
                builder.call(builder.field(builder.use("rows_value"), "push"), builder.use("row_value")),
            ),
            # a record holding an option of an owned value: bound, moved, passed, put in a union
            "ropt": builder.sequence(builder.let("row_value", option_row())),
            "ropt_mv": builder.sequence(
                builder.let("row_value", option_row()), builder.let("second_row", builder.use("row_value"))
            ),
            "ropt_pass": builder.sequence(
                builder.let("row_value", option_row()), call("option_row_sink", builder.use("row_value"))
            ),
            "ropt_tu": builder.sequence(builder.let("union_value", call("option_union_row", option_row()))),
            # a module-level borrow type of a plain record holding an owner (`lt.ref_type`): the whole record read
            # through it, a field of it a borrow of the owner part
            "ropt_wref": builder.sequence(
                builder.let("row_value", option_row()),
                builder.let(
                    "borrow",
                    builder.module_builder.as_(builder.use("row_value"), _lower_use(builder, "option_row_ref")),
                ),
                builder.let("bound_number", builder.field(builder.use("borrow"), "number")),
                builder.let("bound_option", builder.field(builder.use("borrow"), "option")),
            ),
            "ropt_u": builder.sequence(
                builder.let("row_value", option_row()),
                builder.let("union_value", call("option_union_row", builder.use("row_value"))),
            ),
            # the owned option field moved out (`move()` on the field's reference) and its payload moved into the case
            "ropt_fmv": builder.sequence(
                builder.let("row_value", option_row()),
                builder.match_of(
                    move_option_field(),
                    "field_block",
                    None,
                    builder.entry(
                        "some", builder.sequence(builder.let("second_field_block", builder.use("field_block")))
                    ),
                    builder.entry("none", builder.sequence()),
                ),
            ),
            # moved out in both branches
            "ropt_fmvb": builder.sequence(
                builder.let("row_value", option_row()),
                builder.if_else(
                    builder.equal(cell(), builder.number(base)),
                    builder.sequence(builder.let("owner", move_option_field())),
                    builder.sequence(builder.let("other_owner", move_option_field())),
                ),
            ),
            "option_move_twice": builder.sequence(
                builder.let("row_value", option_row()),
                builder.let("owner", move_option_field()),
                builder.let("other_owner", move_option_field()),
            ),
            "option_move_one_branch": builder.sequence(
                builder.let("row_value", option_row()),
                builder.if_only(
                    builder.equal(cell(), builder.number(base)),
                    builder.sequence(builder.let("owner", move_option_field())),
                ),
            ),
            "option_move_whole_use": builder.sequence(
                builder.let("row_value", option_row()),
                builder.let("owner", move_option_field()),
                call("option_row_sink", builder.use("row_value")),
            ),
            "vown": builder.sequence(let_rows(), push_row()),
            "vat": builder.sequence(let_rows(), push_row(), builder.let("kept", builder.field(first_row(), "number"))),
            "vref": builder.sequence(
                let_rows(),
                push_row(),
                builder.let(
                    "borrow",
                    builder.module_builder.as_(builder.field(first_row(), "block"), _lower_use(builder, "block_ref")),
                ),
            ),
            "vset": builder.sequence(
                let_rows(), push_row(), builder.module_builder.set(first_row(), row()), check_inside(1)
            ),
            "vec_element_bind": builder.sequence(let_rows(), push_row(), builder.let("row_value", first_row())),
            "vmv": builder.sequence(let_rows(), push_row(), builder.let("borrow", builder.field(first_row(), "block"))),
            "vpop": builder.sequence(
                let_rows(),
                push_row(),
                builder.let(
                    "option_value", builder.call(builder.field(builder.use("rows_value"), "pop"), builder.tuple())
                ),
            ),
            "vrm": builder.sequence(
                let_rows(),
                push_row(),
                push_row(),
                builder.let(
                    "row_value", builder.call(builder.field(builder.use("rows_value"), "remove"), builder.number(0))
                ),
                check_inside(0),
            ),
            "retb": builder.sequence(builder.let("row_value", call("make_block"))),
            "retr": builder.sequence(builder.let("row_value", call("make_row"))),
            "lfok": builder.sequence(
                builder.let("owner", block()),
                builder.let("row_value", call("identity", builder.use("owner"))),
                builder.let(
                    "reborrow", builder.module_builder.as_(builder.use("row_value"), _lower_use(builder, "block_ref"))
                ),
            ),
            "lifetime_two_mutable": builder.sequence(
                builder.let("owner", block()),
                builder.let("row_value", call("identity", builder.use("owner"))),
                builder.let("second_row", call("identity", builder.use("owner"))),
            ),
            "lifetime_owner_set": builder.sequence(
                builder.let("owner", block()),
                builder.let("row_value", call("identity", builder.use("owner"))),
                builder.module_builder.set(builder.use("owner"), block()),
                builder.let(
                    "reborrow", builder.module_builder.as_(builder.use("row_value"), _lower_use(builder, "block_ref"))
                ),
            ),
            "lftmp": builder.sequence(
                builder.let("owner", block()),
                call("identity", builder.use("owner")),
                call("identity", builder.use("owner")),
            ),
            "lfnest": builder.sequence(
                builder.let("owner", block()),
                builder.let("row_value", call("nested", builder.use("owner"))),
                builder.let(
                    "reborrow", builder.module_builder.as_(builder.use("row_value"), _lower_use(builder, "block_ref"))
                ),
            ),
            "lifetime_nested_use": builder.sequence(
                builder.let("owner", block()),
                builder.let("row_value", call("nested", builder.use("owner"))),
                builder.let("second_row", call("identity", builder.use("owner"))),
            ),
            "lifetime_chain_use": builder.sequence(
                builder.let("owner", block()),
                builder.let("row_value", call("identity", call("identity", builder.use("owner")))),
                builder.let("second_row", call("identity", builder.use("owner"))),
            ),
            "lftwoin": builder.sequence(
                builder.let("owner", block()),
                builder.let("other_owner", block()),
                builder.let("row_value", call("either", builder.use("owner"), builder.use("other_owner"))),
                builder.let(
                    "reborrow", builder.module_builder.as_(builder.use("row_value"), _lower_use(builder, "block_ref"))
                ),
            ),
            "lifetime_two_inputs_set": builder.sequence(
                builder.let("owner", block()),
                builder.let("other_owner", block()),
                builder.let("row_value", call("either", builder.use("owner"), builder.use("other_owner"))),
                builder.module_builder.set(builder.use("other_owner"), block()),
                builder.let(
                    "reborrow", builder.module_builder.as_(builder.use("row_value"), _lower_use(builder, "block_ref"))
                ),
            ),
            "lifetime_shared_as_mutable": builder.sequence(
                builder.let("owner", block()), builder.let("row_value", call("shared_as_mut", builder.use("owner")))
            ),
            "lifetime_local_returned": builder.sequence(
                builder.let("owner", block()), builder.let("row_value", call("bad_local", builder.use("owner")))
            ),
        }

    statements = [builder.let("fails", i32(0))]
    if error_step is not None:
        statements.append(steps(0, 1)[error_step])
    else:
        total = 0
        for number, (name, delta) in enumerate(RUN_STEPS, 1):
            statements.append(steps(total, number)[name])
            total += delta
            statements.append(count_checked(total, number))
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    builder.entry("module", builder.use("llvm_module")),
                    builder.entry("parameters", builder.tuple()),
                    builder.entry("type", builder.use("main_function_type")),
                    builder.entry(
                        "body", builder.stage(builder.sequence(*statements, builder.return_(builder.use("fails"))))
                    ),
                ),
            ),
        )
    )
    top.append(
        root_mode_finish(
            IR if error_step is not None else mode, builder, builder.use("platform"), builder.use("llvm_module")
        )
    )
    return top
