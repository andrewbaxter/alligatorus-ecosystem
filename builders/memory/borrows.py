"""Builders of lifetimes.atz's borrow checking (built into that module by `lifetimes.py`): the borrow types and
the tracked values reached through them.

A borrow type (`borrow_type`: `lifetimes.ref(T)` / `lifetimes.mut(T)`, kind `ref` or `mut`, values.atz's
`borrow_kind_type`) is a reference to a value of type `under`; when `T` is an owner type (`owner_interface`: a type over
an `under` it owns, destructor.atz's owned types) the reference reads as the under and `owned` names the owner type
(assigning through the reference is the owner type's assignment). Every binding of a borrow is a root in the tracker
(the module's `tracker` set); a reference loaded from a root, and everything reached from it through fields
(`delegate_field`), element accessors and methods (`borrow_method`, kinds from values.atz's `method_kind_aspect`) and
`match` (`borrow_union`), carries the root (an `root_reference_type`: its id and the handle leading to the binding,
through which the tracker resolves the root's own state in the context of each check) and the path down from it, and
holds a reservation of its place while it is a value (`host_wrap`, `host_use`). Passed to a call, it is held as a borrow
at its parameter's kind until the call has all its arguments (values.atz's `argument_aspect`): a call's argument borrows
coexist, so two overlapping ones of which one is mutable are refused. A reference to an owned thing refuses to convert
to its plain under (the plain value could outlive the borrow); only a host import's argument gets it, through
values.atz's `plain_aspect`, and the sys surface's `raw` field (`borrow_raw`, named by destructor_sys.atz's `raw_key`
alone: a plain `.raw()` call is refused). The hooks `host_use`, `host_wrap`, `host_concatenate` and the helpers here
that build calls to them are shared with destructor.atz, which binds the same names from this module's exports for its
owned root references."""

from .. import target_builder

from ..source_builder import entry
from ..target_builder import (
    drop_aspect,
    drop_aspect_id,
    argument,
    aspect_call,
    and_bool,
    aspect_id,
    aspect_interface,
    interface_call,
    interface_call_no_argument,
    body,
    bool_type,
    call_result,
    cast_to_panic,
    cast_value,
    code_none,
    code_sequence,
    code_type,
    code_value_no_value,
    code_value_of,
    code_value_code,
    code_value_has_value,
    code_value_type,
    code_value_value_type,
    code_value_value,
    define_interface,
    define_object,
    error_code_value,
    function_definition,
    function_implementation,
    function_fails,
    has_aspect,
    has_aspect_type,
    host_call_record,
    inner_field,
    int_type,
    is_equal,
    is_target_code,
    loc,
    aspect_lookup,
    aspect_of,
    lowered_interface_call_no_argument,
    lowered_object_type,
    aspect_of_type,
    lower_use,
    construct,
    ok_code_value,
    or_bool,
    outer,
    reinterpret,
    return_method,
    self_type,
    object_type,
    as_eresult,
    eval_type,
    type_description,
    type_aspect,
    type_can_convert,
    unwrap_code_value_method,
    unwrap_method,
    use_then,
    xx,
)

TARGET = "lifetimes"


def binding_type(builder):
    return builder.module_builder.eval_binding()


def setter_type(builder):
    return builder.module_builder.builtin("eval", "binding_setter")


def must(builder, result):
    """Unwraps an eresult inside a failing host function, its errors leaving it."""
    return target_builder.must_ok(builder, result)


def record_xx_loc(builder, *fields):
    return builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), *fields)


def retag(builder, code_value, type_):
    """The dynamic value of `code_value` viewed as `type_` (values.atz's `retag_value`; throws for a constant)."""
    return builder.call(
        builder.lower(builder.field(builder.use("values"), "retag_value")),
        builder.record(
            entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", code_value), entry("type", type_)
        ),
    )


def retag_use(builder, result, type_):
    """A wrapping binding's `use` (an eresult(cve)): the value of the under binding's use `result` viewed as `type_`;
    `result`'s errors, or the retag's, as they are."""
    return use_then(
        builder,
        result,
        lambda use_value: as_eresult(builder, retag(builder, use_value, type_), code_value_type(builder)),
        code_value_type(builder),
    )


def under_bind(builder, label, under, bind_result_type, between=(), value=None):
    """Statements opening a wrapping type's `bind`: `under_bind_aspect` the under type `under`'s bind aspect (an error,
    as `label`, without one), `between` (statements before the value is handed down), `under_value` the value handed
    down (`value`; the value retagged to the under type by default) and `bound` the under's bind result."""
    return [
        builder.let(
            "under_bind_aspect", aspect_lookup(builder, xx(builder), under, builder.module_builder.eval_aspect_bind())
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use("under_bind_aspect"), "is_some")),
            return_method(
                builder,
                builder.eresult_error(
                    bind_result_type,
                    loc(builder),
                    builder.concatenate(
                        builder.string(label + ": "),
                        type_description(builder, under),
                        builder.string(" cannot be bound"),
                    ),
                ),
            ),
        ),
        *between,
        builder.let(
            "under_value",
            retag_in_method(builder, argument(builder, "cv"), under, bind_result_type) if value is None else value,
        ),
        builder.let(
            "bound",
            unwrap_method(
                builder,
                interface_call(
                    builder,
                    builder.module_builder.eval_aspect_bind(),
                    "bind",
                    builder.field(builder.use("under_bind_aspect"), "value"),
                    record_xx_loc(builder, entry("cv", builder.use("under_value"))),
                ),
                bind_result_type,
            ),
        ),
    ]


def under_initial_bind(builder, label, under, slot):
    """Statements opening a wrapping type's `initial_bind`: `under_initial_bind_aspect` the under type's initial-bind
    aspect (an error without one) and `bound` its binding over `slot` (the parameter slot expression)."""
    return [
        builder.let(
            "under_initial_bind_aspect",
            aspect_lookup(builder, xx(builder), under, builder.module_builder.eval_aspect_initial_bind()),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use("under_initial_bind_aspect"), "is_some")),
            return_method(
                builder,
                builder.eresult_error(
                    binding_type(builder),
                    loc(builder),
                    builder.concatenate(
                        builder.string(label + ": "),
                        type_description(builder, under),
                        builder.string(" cannot be a parameter"),
                    ),
                ),
            ),
        ),
        builder.let(
            "bound",
            unwrap_method(
                builder,
                interface_call(
                    builder,
                    builder.module_builder.eval_aspect_initial_bind(),
                    "initial_bind",
                    builder.field(builder.use("under_initial_bind_aspect"), "value"),
                    record_xx_loc(builder, entry("slot", slot)),
                ),
                binding_type(builder),
            ),
        ),
    ]


def slot_retagged(builder, under):
    """The parameter slot viewed as one of the under type `under`, as `bind` retags the value: a typed slot (one
    answering values.atz's `retag_slot`: the in-language targets' parameter objects carry their type) retagged; a
    slot carrying no type (the compiler's `eval.binding_slot_dynamic`, a binding id alone) is the slot itself."""
    retag_interface = builder.lower(builder.field(builder.use("values"), "retag_slot"))
    return builder.match_eresult(
        builder.call(
            builder.module_builder.reinterpret(),
            builder.tuple(loc(builder), argument(builder, "slot"), retag_interface),
        ),
        "__typed",
        interface_call(builder, retag_interface, "retag_slot", builder.use("__typed"), under),
        argument(builder, "slot"),
    )


def bind_wrapping(builder, out, object_name, label, under, make_binding, slot=None):
    """`bind` and `initial_bind` of the wrapping type `object_name` over the type `under` (an expression over the type's
    fields): the under type's binding, wrapped by `make_binding(inner, result_type, initial)` (`result_type` the
    method's result type, `initial` whether this is the initial bind: a parameter's); `slot` is the parameter slot
    handed down (the type's own by default)."""
    bind_result_type = builder.module_builder.types_bind_result()
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_bind(),
            entry(
                "bind",
                body(
                    builder,
                    *under_bind(builder, label, under, bind_result_type),
                    builder.return_(
                        builder.eresult_ok(
                            bind_result_type,
                            builder.call(
                                builder.module_builder.eval_bind_result(),
                                builder.record(
                                    entry("code", builder.field(builder.use("bound"), "code")),
                                    entry(
                                        "binding",
                                        make_binding(
                                            builder.field(builder.use("bound"), "binding"), bind_result_type, False
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_initial_bind(),
            entry(
                "initial_bind",
                body(
                    builder,
                    *under_initial_bind(builder, label, under, argument(builder, "slot") if slot is None else slot),
                    builder.return_(
                        builder.eresult_ok(
                            binding_type(builder), make_binding(builder.use("bound"), binding_type(builder), True)
                        )
                    ),
                ),
            ),
        )
    )


def retag_in_method(builder, code_value, type_, result_inner_type):
    return unwrap_method(
        builder, as_eresult(builder, retag(builder, code_value, type_), code_value_type(builder)), result_inner_type
    )


def concatenate_in_method(builder, first, second, result_inner_type):
    return unwrap_method(
        builder,
        as_eresult(
            builder,
            host_call_record(
                builder,
                "host_concatenate",
                entry("xx", xx(builder)),
                entry("loc", loc(builder)),
                entry("first", first),
                entry("second", second),
            ),
            code_type(builder),
        ),
        result_inner_type,
    )


def setter_set(builder, setter, binding, drop_modified):
    return interface_call(
        builder,
        setter_type(builder),
        "set",
        setter,
        record_xx_loc(builder, entry("new_binding", binding), entry("drop_modified", drop_modified)),
    )


def consume_through_cell(builder, inner, cell):
    """Host expression: the use of the binding `inner` through a `binding_cell_setter` over the cell `cell` (a
    `binding_cell` holding it): the value, consumed by what takes it; what that moves out of the binding is recorded in
    the cell (its `get` after is the binding as that left it)."""
    return binding_use(
        builder, inner, construct(builder, "binding_cell_setter", entry("cell", cell)), code_none(builder, loc(builder))
    )


def _setter_current(builder, setter, object_, none, some):
    """The wrapper the parent handle `setter` leads to now (as `get` finds it, an object of type `object_`): `some(it)`,
    or `none` where the parent leads nowhere."""
    return builder.match_of(
        target_builder.setter_get(builder, setter),
        "__current",
        None,
        entry("none", none),
        entry("some", some(reinterpret(builder, builder.use("__current"), object_))),
    )


def setter_set_inner(builder, setter, object_, rebuild, drop_modified):
    """A wrapper binding's part setter `set`: the wrapper the parent handle `setter` leads to now (as `get` finds it,
    an object of type `object_`), rebuilt by `rebuild(current)` around the new inner binding and set through the parent;
    false where the parent leads nowhere. The rebuild reads what changes in the wrapper over its life from `current`,
    not from the fields the setter was made with: a part set after the whole moved must leave it moved."""
    return _setter_current(
        builder,
        setter,
        object_,
        builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
        lambda current: setter_set(builder, setter, rebuild(current), drop_modified),
    )


def setter_get_inner(builder, setter, object_):
    """A wrapper binding's part setter `get`: the binding the parent handle `setter` leads to now, a wrapper of
    object type `object_` (its `inner` the wrapped binding), unwrapped; none where the parent leads nowhere."""
    return _setter_current(
        builder,
        setter,
        object_,
        builder.option_none(binding_type(builder)),
        lambda current: builder.option_some(
            binding_type(builder), builder.call_method(current, "inner", builder.tuple())
        ),
    )


def binding_use(builder, binding, setter, code):
    return interface_call(
        builder,
        binding_type(builder),
        "use",
        binding,
        record_xx_loc(builder, entry("setter", setter), entry("code", code)),
    )


def consumed(builder):
    return builder.call(builder.module_builder.eval_binding_setter_consumed(), builder.tuple())


def drop_value(builder, code_value):
    return builder.call(builder.module_builder.eval_drop_value(), record_xx_loc(builder, entry("cv", code_value)))


def dispatch(builder, own_ids, fallback):
    branches = []
    for id_ in own_ids:
        branches.append(
            (
                builder.equal(argument(builder, "key"), id_),
                builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
            )
        )
    return builder.module_builder.if_of(branches, fallback)


def tracker(builder):
    """The borrow tracker: the module's lifetimes set."""
    return builder.lower(builder.use("tracker"))


def _method_kind_interface(builder):
    return builder.lower(builder.field(builder.use("values"), "method_kind_aspect"))


def path_type(builder):
    """A borrow's path: the field keys from its root."""
    return builder.list_type(builder.module_builder.types_constkey())


def _path_add(builder, path, key):
    """A new path: `path` with `key` appended."""
    return builder.sequence(
        builder.let("__new_path", builder.list_new(builder.module_builder.types_constkey())),
        builder.foreach(path, "__path_key", builder.push(builder.use("__new_path"), builder.use("__path_key"))),
        builder.push(builder.use("__new_path"), key),
        builder.return_(builder.use("__new_path")),
    )


def borrow_kind_type(builder):
    """The borrow kind type (values.atz), at module level."""
    return builder.field(builder.use("values"), "borrow_kind_type")


def borrow_kind(builder, mutable):
    """A borrow kind value (in a host body): `borrow_kind_mut` or `borrow_kind_ref`."""
    return builder.call(
        builder.lower(builder.field(builder.use("values"), "borrow_kind_mut" if mutable else "borrow_kind_ref")),
        builder.record(),
    )


def is_mutable(builder, kind):
    """Whether the borrow kind `kind` is the mutable one."""
    return builder.match_of(
        kind,
        "__kind",
        None,
        entry("mut", builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
        entry("ref", builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
    )


def kind_equal(builder, first_kind, second_kind):
    return builder.equal(is_mutable(builder, first_kind), is_mutable(builder, second_kind))


def kind_min(builder, first_kind, second_kind):
    """The weaker of two borrow kinds: mutable only when both are."""
    return builder.if_else(
        and_bool(builder, is_mutable(builder, first_kind), is_mutable(builder, second_kind)),
        first_kind,
        borrow_kind(builder, False),
    )


def kind_above(builder, asked, given):
    """Whether the kind `asked` wants more than the kind `given` allows (a mutable borrow of a shared reference)."""
    return and_bool(builder, is_mutable(builder, asked), builder.not_(is_mutable(builder, given)))


def method_self_is(builder, method_self, tag):
    """Whether the method self kind `method_self` is the variant `tag` (`shared`, `mut`, `inherit`)."""
    return builder.match_of(
        method_self,
        "__method_self",
        builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
        entry(tag, builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
    )


def method_result_is_borrow(builder, method_result):
    return builder.match_of(
        method_result,
        "__method_result",
        None,
        entry("borrow", builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
        entry("value", builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
    )


def borrow_type(builder, kind, under, owned, declared, origin, path, held, level=None, loans=None, payload=None):
    """A borrow type (`borrow_type`); `level` its declared level (a `lifetimes.func` input or output, else none),
    `loans` the loans it holds besides its origin's (a function's result: none else); `payload` marks a `match` payload
    read in place (`_payload_in_place`), whose binding is no root (`borrow_binding`'s `alias`): what derives from it,
    the bound reference's provenance, is the matched place's (false for every other borrow, derived ones included)."""
    return builder.module_builder.as_(
        construct(
            builder,
            "borrow_type",
            entry("kind", kind),
            entry("under", under),
            entry("owned", owned),
            entry("declared", declared),
            entry("origin", origin),
            entry("path", path),
            entry("held", held),
            entry("level", level if level is not None else builder.option_none(input_output_level_type(builder))),
            entry("loans", loans if loans is not None else builder.list_new(loan_type(builder))),
            entry("payload", payload if payload is not None else builder.boolean(False)),
        ),
        builder.module_builder.eval_type(),
    )


def _module_type(builder, name, make):
    """The record type `make()` (written at module level) bound once at the module's top level as `name` and read by
    name, lowered into the stage of each use (constants.py's module definitions)."""
    return builder.module_builder.definition(name, make)


def root_reference_type(builder):
    """A root reference: a root binding's id in the tracker and the handle (`eval.binding_setter`) leading to the
    binding in a context, which resolves the root's current state there (its fork's)."""

    def make():
        return [
            builder.let(
                "type_root_reference",
                builder.record(entry("id", int_type(builder)), entry("setter", setter_type(builder))),
            )
        ]

    return _module_type(builder, "type_root_reference", make)


def root_reference(builder, id_, setter):
    return builder.record(entry("id", id_), entry("setter", setter))


def stake_type(builder):
    """One stake of a reservation on a root: the reservation's id, the kind and the path borrowed, and where and how
    (`how`) it was registered, for the errors of a drop it outlives and of a use it refuses."""

    def make():
        return [
            builder.let(
                "type_stake",
                builder.record(
                    entry("id", int_type(builder)),
                    entry("kind", borrow_kind_type(builder)),
                    entry("path", path_type(builder)),
                    entry("loc", builder.types_loc()),
                    entry("how", builder.module_builder.types_string()),
                ),
            )
        ]

    return _module_type(builder, "type_stake", make)


def root_state_type(builder):
    """A root binding's own tracker state: its live stakes. A value: never written after it is made. A registration
    or release makes a new state and replaces the root binding with one holding it (`root_interface`'s `retracked`,
    set through the root reference's handle), so a fork shares its source's state and a merge unions the branches'."""

    def make():
        return [builder.let("type_root_state", builder.record(entry("stakes", builder.list_type(stake_type(builder)))))]

    return _module_type(builder, "type_root_state", make)


def retracked(builder, root_binding, state):
    """Expression: the root binding `root_binding` (an `eval.binding` implementing `root_interface`) holding the
    tracker state `state` instead of its own, everything else as it is."""
    return interface_call(
        builder,
        lowered_object_type(builder, "root_interface"),
        "retracked",
        reinterpret(builder, root_binding, "root_interface"),
        state,
    )


def states_merge(builder, self_state, others, object_, name):
    """Statements binding `name` to the merged root state of a binding (`self_state` this branch's) and its `others`
    (`object_` bindings, their `state` read): the union of the branches' stakes (tracker `state_merge`)."""
    return [
        builder.let(name + "_others", builder.list_new(root_state_type(builder))),
        builder.foreach(
            others,
            "other_binding",
            builder.push(
                builder.use(name + "_others"),
                builder.call_method(
                    reinterpret(builder, builder.use("other_binding"), object_), "state", builder.tuple()
                ),
            ),
        ),
        builder.let(
            name,
            builder.call_method(
                tracker(builder),
                "state_merge",
                builder.record(entry("self", self_state), entry("others", builder.use(name + "_others"))),
            ),
        ),
    ]


def _reserve(builder, root, path, kind):
    """Expression: a new reservation (a borrow of `kind` registered unchecked) of `path` of `root` (a
    `root_reference_type`); its id, an eresult (a reservation needs a live root)."""
    return builder.call_method(
        tracker(builder),
        "reserve",
        builder.record(
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("root", root),
            entry("path", path),
            entry("kind", kind),
            entry("id", builder.call_method(tracker(builder), "next_id", builder.tuple())),
        ),
    )


def load_held(builder, root, path, result_inner_type):
    """Statement value: the reservation id a reference made by a load (an access, a borrow binding's use) holds:
    shared, of `path` of `root` (the mutation it may lead to is checked at its use, two-phase); the method (yielding
    an eresult of `result_inner_type`) leaves on an error."""
    return unwrap_method(builder, _reserve(builder, root, path, borrow_kind(builder, False)), result_inner_type)


def cast_held(builder, kind, root, path, result_inner_type):
    """Statement value: the reservation (an option) a borrow of `kind` made by a cast to a borrow type holds: of
    `path` of `root`, at the cast's kind. The borrow exists as a value from the cast on, so until it is consumed
    (converted, bound, held by a call, dropped) the root is not moved, dropped or used in a way the borrow excludes
    (a mutable one: any other use of a related path; `f(x as mut, x.move())`, `f(x as mut, x as ref)`: a call holds
    its arguments' borrows only once it has them all). The method (yielding an eresult of `result_inner_type`) leaves on
    an error."""
    return builder.option_some(
        int_type(builder), unwrap_method(builder, _reserve(builder, root, path, kind), result_inner_type)
    )


def optional_int_type(builder):
    """The type of an optional id: a reservation a reference holds (none for no reservation), a level assigned."""
    return builder.call(builder.module_builder.types_option(), int_type(builder))


def optional_level_type(builder):
    """A lifetime level a reference carries (`lifetimes.input`): an int, none for a reference that has none. A level
    never leaves the body of the function it belongs to (a result leaves as a level-less borrow; a borrow is never
    stored in a field or element), so every level in a body is that function's own."""
    return builder.call(builder.module_builder.types_option(), int_type(builder))


def input_output_level_type(builder):
    """A borrow type's declared level: the level and whether the type is a function's output (else one of its inputs,
    or a call's result inside a body: what it carries)."""

    def make():
        return [
            builder.let(
                "type_input_output_level",
                builder.record(entry("level", int_type(builder)), entry("output", bool_type(builder))),
            )
        ]

    return _module_type(builder, "type_input_output_level", make)


def optional_input_output_level_type(builder):
    return builder.call(builder.module_builder.types_option(), input_output_level_type(builder))


def loan_type(builder):
    """A loan a value holds on a root besides its origin's (a function's result on its borrowed arguments' roots; a
    block landing on the roots of its arrivals other than its origin's): the root (a `root_reference_type`), the path
    borrowed, the kind it is borrowed as (the parameter's: a mutable borrow stays one while the result lives, whatever
    the result's kind; a landing's kind) and the id of that borrow in the tracker (registered where the value is made,
    ended where it is)."""

    def make():
        return [
            builder.let(
                "type_loan",
                builder.record(
                    entry("root", root_reference_type(builder)),
                    entry("path", path_type(builder)),
                    entry("kind", borrow_kind_type(builder)),
                    entry("id", int_type(builder)),
                    entry("via", builder.list_type(int_type(builder))),
                ),
            )
        ]

    return _module_type(builder, "type_loan", make)


def _loan_specification_type(builder):
    """A loan to register (in a body): the root, the path, the kind and the payload bindings the borrowed argument
    reaches the root through (`origin_type`'s `via`)."""
    return builder.record(
        entry("root", root_reference_type(builder)),
        entry("path", path_type(builder)),
        entry("kind", builder.lower(borrow_kind_type(builder))),
        entry("via", builder.list_type(int_type(builder))),
    )


def loans_release(builder, loans):
    """Statement: the loans `loans` end (`_loans_release_statement`), the host function `host_loans_release`."""
    return builder.sequence(
        builder.let(
            "__released",
            host_call_record(
                builder,
                "host_loans_release",
                entry("xx", xx(builder)),
                entry("loc", loc(builder)),
                entry("loans", loans),
            ),
        )
    )


def _loans_release_statement(builder, loans):
    """Statement: the loans `loans` end (each its stake on its root; a root out of scope has nothing to end): their
    value is consumed, dropped or has become a binding's."""
    return builder.foreach(
        loans,
        "__loan",
        builder.sequence(
            builder.let(
                "__unborrowed",
                builder.call_method(
                    tracker(builder),
                    "unborrow",
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("root", builder.field(builder.use("__loan"), "root")),
                        entry("id", builder.field(builder.use("__loan"), "id")),
                    ),
                ),
            )
        ),
    )


def loans_add(builder, into, loans, variable_name):
    """Statement: the loans of `loans` not yet in the list `into` (by id) are pushed onto it (`variable_name` names the
    loop variables): the union of loan lists, a loan held under several ids kept under each (every id is a stake of its
    own; the branches of a merge register the same loan under their own ids)."""
    return builder.foreach(
        loans,
        variable_name,
        builder.if_only(
            builder.not_(
                target_builder.any_of(
                    builder,
                    into,
                    variable_name + "_existing",
                    builder.equal(
                        builder.field(builder.use(variable_name + "_existing"), "id"),
                        builder.field(builder.use(variable_name), "id"),
                    ),
                    variable_name + "_label",
                )
            ),
            builder.push(into, builder.use(variable_name)),
        ),
    )


def origin_type(builder):
    """A reference's provenance: its root binding (a `root_reference_type`: the id and the handle resolving the root's
    state in the context of a use), the level it carries (inside a function made by `lifetimes.func`: reached from a
    parameter of that level; else none), and the payload bindings it reaches the root through (`via`, ids: Rust's
    `match &slot { Some(h) => .. }` binds `h` as a reborrow of `slot`'s place, no root of its own; each holds its borrow
    of the root, which what derives from it never conflicts with)."""

    def make():
        return [
            builder.let(
                "type_origin",
                builder.record(
                    entry("root", root_reference_type(builder)),
                    entry("level", optional_level_type(builder)),
                    entry("via", builder.list_type(int_type(builder))),
                ),
            )
        ]

    return _module_type(builder, "type_origin", make)


def optional_origin_type(builder):
    """The type of a reference's provenance: none for a reference nothing checks against."""
    return builder.call(builder.module_builder.types_option(), origin_type(builder))


def origin_of(builder, root, level=None, via=None):
    """The provenance (an option) rooted at `root` (a `root_reference_type`)."""
    return builder.option_some(
        origin_type(builder),
        builder.record(
            entry("root", root),
            entry("level", level if level is not None else builder.option_none(int_type(builder))),
            entry("via", via if via is not None else builder.list_new(int_type(builder))),
        ),
    )


def origin_level(builder, origin):
    """The level the provenance `origin` (one that has a root) carries, an option."""
    return builder.field(builder.field(origin, "value"), "level")


def no_origin(builder):
    return builder.option_none(origin_type(builder))


def has_origin(builder, origin):
    return builder.field(origin, "is_some")


def origin_root(builder, origin):
    """The root (a `root_reference_type`) of the provenance `origin` (one that has a root)."""
    return builder.field(builder.field(origin, "value"), "root")


def origin_via(builder, origin):
    """The payload bindings the provenance `origin` (one that has a root) reaches its root through."""
    return builder.field(builder.field(origin, "value"), "via")


def optional_type_type(builder):
    """The type of an optional type: a reference's owned type, when its referent is an owned thing."""
    return builder.call(builder.module_builder.types_option(), eval_type(builder))


def has_owned(builder, owned):
    return builder.field(owned, "is_some")


def _unreserve_call(builder, origin, held):
    """Statement: reservation `held` of the reference with provenance `origin` ends (`_unreserve`), the host function
    `host_unreserve`."""
    return builder.sequence(
        builder.let(
            "__unreserved",
            host_call_record(
                builder,
                "host_unreserve",
                entry("xx", xx(builder)),
                entry("loc", loc(builder)),
                entry("origin", origin),
                entry("held", held),
            ),
        )
    )


def _unreserve(builder, origin, held):
    """Statement: reservation `held` (an option) of the reference with provenance `origin` ends: its stake on the
    root (nothing when `held` is none: no reservation; a reservation always has a root)."""
    return builder.if_only(
        builder.field(held, "is_some"),
        builder.sequence(
            builder.let(
                "__rel",
                builder.call_method(
                    tracker(builder),
                    "unborrow",
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("root", origin_root(builder, origin)),
                        entry("id", builder.field(held, "value")),
                    ),
                ),
            )
        ),
    )


def promote_in_method(builder, origin, held, path, kind, how, result_inner_type):
    """Statement value: the reference with provenance `origin` (one with a root) at `path`, holding reservation `held`
    (an option: none for a root's own reference, an owned binding's), becomes a borrow at `kind` (`how`: an argument,
    a receiver, carried) checked against the live borrows (tracker `borrow_as`), under the reservation's own id (the
    type goes on naming it) or, holding none, a new one; the id."""
    return builder.sequence(
        builder.let(
            "__promoted_id",
            builder.if_else(
                builder.field(held, "is_some"),
                builder.field(held, "value"),
                builder.call_method(tracker(builder), "next_id", builder.tuple()),
            ),
        ),
        builder.let(
            "__promoted_borrow",
            unwrap_method(
                builder,
                builder.call_method(
                    tracker(builder),
                    "borrow_as",
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("root", origin_root(builder, origin)),
                        entry("from", held),
                        entry("to", builder.use("__promoted_id")),
                        entry("path", path),
                        entry("kind", kind),
                        entry("via", origin_via(builder, origin)),
                        entry("how", builder.string(how)),
                    ),
                ),
                result_inner_type,
            ),
        ),
        builder.return_(builder.use("__promoted_id")),
    )


def level_view(builder, under, owned, root, result_inner_type):
    """Statement value: the view of a level reference cast from a root binding's reference (lifetimes.atz's owner
    binding, destructor.atz's owned binding): a shared borrow of `under` (`owned`: the root's owned type when `under`
    is its under, an option) rooted at `root` (a `root_reference_type`), holding the cast's reservation (the method,
    yielding an eresult of `result_inner_type`, leaves on an error)."""
    return borrow_type(
        builder,
        borrow_kind(builder, False),
        under,
        owned,
        builder.boolean(True),
        origin_of(builder, root),
        empty_path(builder),
        cast_held(builder, borrow_kind(builder, False), root, empty_path(builder), result_inner_type),
    )


def reservation_end(builder, type_):
    """Statement: the reservation the borrow type `type_` holds ends (nothing when it holds none): its value is consumed
    by host code deriving another borrow from its provenance (which registers its own when bound)."""
    return _unreserve(builder, borrow_type_field(builder, type_, "origin"), borrow_type_field(builder, type_, "held"))


def is_output(builder, input_output_level):
    """Whether the declared level `input_output_level` (an option) is a function's output."""
    return and_bool(
        builder, builder.field(input_output_level, "is_some"), builder.field(input_output_level, "value", "output")
    )


def level_within(builder, level, input_output_level):
    """Whether the carried level `level` (an option) is at or before the declared level `input_output_level`."""
    return and_bool(
        builder,
        builder.field(level, "is_some"),
        builder.not_(
            builder.module_builder.operator_gt(
                builder.field(level, "value"), builder.field(input_output_level, "level")
            )
        ),
    )


def carried_level(builder, origin, input_output_level):
    """The level a reference carries: its provenance's (reached from a parameter), else its own declared level when
    that is not an output (a call's result inside a body), else none."""
    return builder.if_else(
        has_origin(builder, origin),
        origin_level(builder, origin),
        builder.if_else(
            and_bool(
                builder,
                builder.field(input_output_level, "is_some"),
                builder.not_(builder.field(input_output_level, "value", "output")),
            ),
            builder.option_some(int_type(builder), builder.field(input_output_level, "value", "level")),
            builder.option_none(int_type(builder)),
        ),
    )


def borrow_field(builder, type_, field):
    """The field `field` of the borrow type `type_` (`borrow_type_field`), the host function `host_borrow_<field>`."""
    return host_call_record(builder, "host_borrow_" + field, entry("xx", xx(builder)), entry("type", type_))


def borrow_type_field(builder, type_, field):
    return aspect_call(builder, xx(builder), type_, "borrow_type_interface", field)


def _view_interface(builder):
    """elem_view.atz's view interface (the module binds the imported `elem_view`), in a body one level down."""
    return builder.lower(builder.field(builder.use("elem_view"), "element_view_interface"))


def is_view_of(builder, type_, under_):
    """Whether `type_` is an element view (elem_view.atz) over `under_`, or over an owner type (`owner_interface`)
    reading as `under_` (an element that is an owned union, viewed as its tuple): the place of an element its container
    holds, which a borrow of `under_` borrows as it is."""
    return and_bool(
        builder,
        has_aspect_type(builder, xx(builder), type_, _view_interface(builder)),
        or_bool(
            builder,
            is_equal(
                builder,
                xx(builder),
                under_,
                interface_call_no_argument(
                    builder,
                    _view_interface(builder),
                    "under",
                    aspect_of_type(builder, xx(builder), type_, _view_interface(builder)),
                ),
            ),
            is_owner_over(
                builder,
                interface_call_no_argument(
                    builder,
                    _view_interface(builder),
                    "under",
                    aspect_of_type(builder, xx(builder), type_, _view_interface(builder)),
                ),
                under_,
            ),
        ),
    )


def is_owner_over(builder, under_, destination_under):
    """Whether `under_` is an owner type (`owner_interface`) whose under is `destination_under`: a reference to it reads
    as that (an owned union's view over its tuple), so a borrow over `destination_under` takes it as it is."""
    return and_bool(
        builder,
        has_aspect(builder, xx(builder), under_, "owner_interface"),
        is_equal(
            builder,
            xx(builder),
            aspect_call(builder, xx(builder), under_, "owner_interface", "under"),
            destination_under,
        ),
    )


def is_borrow_type_over_call(builder, under_, destination):
    """`is_borrow_type_over` as the host function `host_is_borrow_type_over`."""
    return host_call_record(
        builder,
        "host_is_borrow_type_over",
        entry("xx", xx(builder)),
        entry("loc", loc(builder)),
        entry("under", under_),
        entry("type", destination),
    )


def is_borrow_type_over(builder, under_, destination):
    """Whether `destination` is a borrow type over `under_`, over a type it converts to (an upcast), over what `under_`
    reads as when it is an owner (`is_owner_over`) or, `under_` an element view, over the viewed type (the element's
    place borrowed)."""
    return and_bool(
        builder,
        _is_borrow_type_expression(builder, destination),
        or_bool(
            builder,
            or_bool(
                builder,
                is_equal(builder, xx(builder), under_, borrow_type_field(builder, destination, "under")),
                type_can_convert(
                    builder, xx(builder), loc(builder), under_, borrow_type_field(builder, destination, "under")
                ),
            ),
            or_bool(
                builder,
                is_owner_over(builder, under_, borrow_type_field(builder, destination, "under")),
                is_view_of(builder, under_, borrow_type_field(builder, destination, "under")),
            ),
        ),
    )


def _is_dynamic(builder, code_value):
    """Whether the value of `code_value` is a dynamic value (one a reference can be retagged over), not a constant
    (values.atz's `is_dynamic_value`)."""
    return builder.call(
        builder.lower(builder.field(builder.use("values"), "is_dynamic_value")),
        builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", code_value)),
    )


OPERATORS = [
    "add",
    "sub",
    "mul",
    "div",
    "mod",
    "and",
    "or",
    "xor",
    "shl",
    "shr",
    "ushr",
    "eq",
    "ne",
    "lt",
    "le",
    "gt",
    "ge",
    "neg",
    "bit_not",
]


def is_operator_key(builder, key):
    """Whether the aspect key `key` is an operator's (the module function `operator_key_is`)."""

    def make():
        result = builder.equal(argument(builder, "key"), target_builder.operator_id(builder, OPERATORS[0]))
        for operator in OPERATORS[1:]:
            result = or_bool(
                builder, result, builder.equal(argument(builder, "key"), target_builder.operator_id(builder, operator))
            )
        return body(builder, builder.return_(result))

    function = target_builder.module_function(
        builder,
        "operator_key_is",
        [("key", builder.module_builder.types_unique)],
        lambda: bool_type(builder),
        make,
    )
    return target_builder.module_function_call(builder, function, entry("key", key))


def reference_aspect(builder):
    """The compiler's reference aspect (`eval.aspect_reference`, docs/borrows-per-target-2026-11-20.md): what a target
    type answers for its places, and all the library asks of the target about a reference: `ref_type`, `is_place`,
    `make`, `read`, `write`, `materialize`. The library holds no dynamic model of a reference."""
    return builder.module_builder.eval_aspect_reference()


def has_reference(builder, under):
    """Whether the target's places of type `under` can be referenced (the type answers the reference aspect): only
    then are there borrows of them."""
    return has_aspect_type(builder, xx(builder), under, reference_aspect(builder))


def reference_kind(builder, kind):
    """The compiler's reference kind of the borrow kind `kind` (values.atz's `borrow_kind_ref`/`borrow_kind_mut`; a
    constant kind is widened to the kind type first: a match sees both variants)."""
    return builder.match_of(
        builder.module_builder.as_(kind, builder.lower(borrow_kind_type(builder))),
        "__kind",
        None,
        entry("mut", builder.module_builder.eval_reference_kind_mut()),
        entry("ref", builder.module_builder.eval_reference_kind_ref()),
    )


def _reference_call(builder, method, type_, code_value, *fields):
    """The reference aspect of the type `type_`'s `method` on `{xx, loc, cv, fields...}`."""
    return interface_call(
        builder,
        reference_aspect(builder),
        method,
        aspect_of_type(builder, xx(builder), type_, reference_aspect(builder)),
        record_xx_loc(builder, entry("cv", code_value), *fields),
    )


def ref_type(builder, under, kind):
    """The target's type of a reference to an `under` place at `kind` (the aspect's `ref_type`): what a borrow of
    such a place is to the target (its storage, size, alignment, zero: `_borrow_type_implementation`'s dispatch): the
    module function `borrow_ref_type`."""

    def make():
        return body(
            builder,
            builder.return_(
                interface_call(
                    builder,
                    reference_aspect(builder),
                    "ref_type",
                    aspect_of_type(builder, xx(builder), argument(builder, "under"), reference_aspect(builder)),
                    builder.record(
                        entry("xx", xx(builder)), entry("kind", reference_kind(builder, argument(builder, "kind")))
                    ),
                )
            ),
        )

    function = target_builder.module_function(
        builder,
        "borrow_ref_type",
        [
            ("xx", lambda: target_builder.xx_type(builder)),
            ("under", lambda: eval_type(builder)),
            ("kind", lambda: borrow_kind_type(builder)),
        ],
        lambda: eval_type(builder),
        make,
    )
    return target_builder.module_function_call(
        builder, function, entry("xx", xx(builder)), entry("under", under), entry("kind", kind)
    )


def reference_is_place(builder, under, code_value):
    """Whether the dynamic value `code_value` (of `under`, which it is retagged to) is a place the target can reference
    (the aspect's `is_place`: what `make` accepts at some kind; a temporary is not). Asked before `make` where a value
    that is not a place is not an error but a plain value: `make`'s own errors are then the target's refusals, and
    propagate."""
    return interface_call(
        builder,
        reference_aspect(builder),
        "is_place",
        aspect_of_type(builder, xx(builder), under, reference_aspect(builder)),
        builder.record(entry("xx", xx(builder)), entry("cv", retag(builder, code_value, under))),
    )


def as_reference(builder, under, code_value, kind):
    """The borrow value `code_value` without its code (grafted, it would run again) as the target's reference type."""
    return retag(
        builder,
        code_value_of(builder, code_none(builder, loc(builder)), code_value_value(builder, code_value)),
        ref_type(builder, under, kind),
    )


def reference_make_eresult(builder, under, code_value, kind):
    """eresult(cve): the reference at `kind` to the place `code_value` (a value of `under`, which it is retagged to), a
    value of the reference type over `under` (`ref_type`: the aspect's `make`); an error for a type the target cannot
    reference, a constant, or what the target refuses (a value that is not a place: a temporary, nothing to borrow).
    `code_value` is evaluated once."""
    no_reference = error_code_value(
        builder,
        loc(builder),
        builder.concatenate(
            builder.string("borrow: "),
            type_description(builder, under),
            builder.string(" cannot be referenced on this target: it cannot be borrowed"),
        ),
    )
    constant = error_code_value(
        builder,
        loc(builder),
        builder.concatenate(
            builder.string("borrow: a constant "),
            type_description(builder, under),
            builder.string(" is not a place: it cannot be borrowed"),
        ),
    )
    make = _reference_call(
        builder,
        "make",
        under,
        retag(builder, builder.use("__lac"), under),
        entry("kind", reference_kind(builder, kind)),
    )
    return builder.module_builder.labeled(
        "__la",
        builder.sequence(
            builder.let("__lac", code_value),
            builder.module_builder.return_to(
                "__la",
                builder.if_else(
                    builder.not_(has_reference(builder, under)),
                    no_reference,
                    builder.if_else(builder.not_(_is_dynamic(builder, builder.use("__lac"))), constant, make),
                ),
            ),
        ),
    )


def _reference_function_call(builder, name, under, code_value, kind):
    return host_call_record(
        builder,
        name,
        entry("xx", xx(builder)),
        entry("loc", loc(builder)),
        entry("under", under),
        entry("cv", code_value),
        entry("kind", kind),
    )


def reference_make_call(builder, under, code_value, kind):
    """`reference_make_eresult` as the host function `host_reference_make` (`_reference_functions`)."""
    return _reference_function_call(builder, "host_reference_make", under, code_value, kind)


def reference_read_eresult(builder, under, code_value, kind):
    """eresult(cve): the place the borrow `code_value` (a value of the reference type over `under` at `kind`) denotes,
    as a value of `under` (the host function `host_reference_read`)."""
    return _reference_function_call(builder, "host_reference_read", under, code_value, kind)


def reference_materialize_eresult(builder, under, code_value, kind):
    """eresult(cve): the borrow `code_value` as the target keeps it past the expression it was made in (the host
    function `host_reference_materialize`)."""
    return _reference_function_call(builder, "host_reference_materialize", under, code_value, kind)


# The host functions over a reference aspect (`{xx, loc, under, cv, kind}`, yielding an eresult of a code value):
# lifetimes.atz defines them (`_reference_functions`), destructor.atz and readonly.atz bind its (`bind_functions`).
REFERENCE_FUNCTIONS = ["host_reference_make", "host_reference_read", "host_reference_materialize"]
# The tracker releases (`{xx, loc, origin, held}`, `{xx, loc, loans}`, yielding `()`): `_unreserve`,
# `_loans_release_statement`.
RELEASE_FUNCTIONS = ["host_unreserve", "host_loans_release", "host_release_all"]
# The borrow type predicates (`{xx, type}`; `{xx, loc, under, type}` for `host_is_borrow_type_over`): defined with the
# reference functions, implemented after the borrow type (`_borrow_type_implementation`).
PREDICATE_FUNCTIONS = ["host_is_borrow_type", "host_is_borrow_type_over"]
# The borrow type's fields (`borrow_type_interface`), each read by the host function `host_borrow_<field>`
# (`{xx, type}`).
BORROW_FIELDS = ["kind", "under", "owned", "declared", "origin", "path", "held", "level", "loans", "payload"]
FIELD_FUNCTIONS = ["host_borrow_" + field for field in BORROW_FIELDS]


def borrow_field_types(builder):
    """The types of `BORROW_FIELDS`, at module level."""
    return [
        borrow_kind_type(builder),
        eval_type(builder),
        optional_type_type(builder),
        bool_type(builder),
        optional_origin_type(builder),
        path_type(builder),
        optional_int_type(builder),
        optional_input_output_level_type(builder),
        builder.list_type(loan_type(builder)),
        bool_type(builder),
    ]


def _reference_functions(builder, out):
    """The host functions `REFERENCE_FUNCTIONS`: `reference_make_eresult`, `_reference_read_expression` and
    `_reference_materialize_expression` over the argument's `under`, `cv` and `kind`."""
    argument_type = builder.record(
        entry("xx", builder.types_expr_context()),
        entry("loc", builder.types_loc()),
        entry("under", eval_type(builder)),
        entry("cv", code_value_type(builder)),
        entry("kind", borrow_kind_type(builder)),
    )
    for name, expression in zip(
        REFERENCE_FUNCTIONS,
        [reference_make_eresult, _reference_read_expression, _reference_materialize_expression],
    ):
        function_definition(
            builder,
            out,
            TARGET,
            name,
            argument_type,
            builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
        )
        function_implementation(
            builder,
            out,
            name,
            body(
                builder,
                builder.return_(
                    expression(builder, argument(builder, "under"), argument(builder, "cv"), argument(builder, "kind"))
                ),
            ),
        )
    xx_loc = [entry("xx", builder.types_expr_context()), entry("loc", builder.types_loc())]
    # The borrow type aspect of `type` (`{xx, type}`), each field function reads its field of.
    function_definition(
        builder,
        out,
        TARGET,
        "host_borrow_type",
        builder.record(entry("xx", builder.types_expr_context()), entry("type", eval_type(builder))),
        object_type(builder, "borrow_type_interface"),
    )
    function_implementation(
        builder,
        out,
        "host_borrow_type",
        body(
            builder,
            builder.return_(aspect_of(builder, xx(builder), argument(builder, "type"), "borrow_type_interface")),
        ),
    )
    for field, type_ in zip(BORROW_FIELDS, borrow_field_types(builder)):
        function_definition(
            builder,
            out,
            TARGET,
            "host_borrow_" + field,
            builder.record(entry("xx", builder.types_expr_context()), entry("type", eval_type(builder))),
            type_,
        )
        function_implementation(
            builder,
            out,
            "host_borrow_" + field,
            body(
                builder,
                builder.return_(
                    lowered_interface_call_no_argument(
                        builder,
                        "borrow_type_interface",
                        field,
                        host_call_record(
                            builder,
                            "host_borrow_type",
                            entry("xx", xx(builder)),
                            entry("type", argument(builder, "type")),
                        ),
                    )
                ),
            ),
        )
    for name, fields, statement in [
        (
            "host_unreserve",
            [entry("origin", optional_origin_type(builder)), entry("held", optional_int_type(builder))],
            lambda: _unreserve(builder, argument(builder, "origin"), argument(builder, "held")),
        ),
        (
            "host_loans_release",
            [entry("loans", builder.list_type(loan_type(builder)))],
            lambda: _loans_release_statement(builder, argument(builder, "loans")),
        ),
        (
            "host_release_all",
            [
                entry("origin", optional_origin_type(builder)),
                entry("held", optional_int_type(builder)),
                entry("loans", builder.list_type(loan_type(builder))),
            ],
            lambda: builder.sequence(
                _unreserve(builder, argument(builder, "origin"), argument(builder, "held")),
                _loans_release_statement(builder, argument(builder, "loans")),
            ),
        ),
    ]:
        function_definition(builder, out, TARGET, name, builder.record(*xx_loc, *fields), builder.tuple())
        function_implementation(builder, out, name, body(builder, statement(), builder.return_(builder.tuple())))
    function_definition(
        builder,
        out,
        TARGET,
        "host_is_borrow_type",
        builder.record(entry("xx", builder.types_expr_context()), entry("type", eval_type(builder))),
        bool_type(builder),
    )
    function_definition(
        builder,
        out,
        TARGET,
        "host_is_borrow_type_over",
        builder.record(
            entry("xx", builder.types_expr_context()),
            entry("loc", builder.types_loc()),
            entry("under", eval_type(builder)),
            entry("type", eval_type(builder)),
        ),
        bool_type(builder),
    )


def bind_functions(builder, out, library):
    """Statements binding the host functions `REFERENCE_FUNCTIONS` and `PREDICATE_FUNCTIONS` lifetimes.atz (the imported
    module `library`) defines, for the borrow builders here."""
    for name in REFERENCE_FUNCTIONS + PREDICATE_FUNCTIONS + RELEASE_FUNCTIONS + FIELD_FUNCTIONS:
        out.append(builder.let(name, builder.field(library, name)))


def reference_make_in_method(builder, under, code_value, kind, type_, result_inner_type):
    """Statement value: the reference to the place `code_value` (`reference_make_eresult`) as a value of the borrow type
    `type_`; the errors leave the method."""
    return retag_in_method(
        builder,
        unwrap_method(builder, reference_make_call(builder, under, code_value, kind), result_inner_type),
        type_,
        result_inner_type,
    )


def is_reference_place(builder, under, code_value, kind):
    """Whether the borrow value `code_value` (of a reference type over `under` at `kind`) is itself held at a place (a
    composite's part where the composite stores it): the reference type's own `is_place` over it. A reference type
    the target cannot reference holds no borrow at a place."""
    target_reference_type = ref_type(builder, under, kind)
    return and_bool(
        builder,
        has_reference(builder, target_reference_type),
        reference_is_place(builder, target_reference_type, code_value),
    )


def _reference_read_expression(builder, under, code_value, kind):
    """eresult(cve): the place the borrow `code_value` (a value of the reference type over `under` at `kind`) denotes,
    as a value of `under` (the aspect's `read`); the result is `code_value`'s code, then the read's. `code_value` is
    evaluated once.
    """
    return builder.module_builder.labeled(
        "__read",
        builder.sequence(
            builder.let("__read_input", code_value),
            builder.module_builder.return_to(
                "__read",
                builder.match_eresult(
                    _reference_call(
                        builder, "read", under, as_reference(builder, under, builder.use("__read_input"), kind)
                    ),
                    "__read_place",
                    builder.match_eresult(
                        code_sequence(
                            builder,
                            code_value_code(builder, builder.use("__read_input")),
                            code_value_code(builder, builder.use("__read_place")),
                        ),
                        "__read_code",
                        as_eresult(
                            builder,
                            retag(
                                builder,
                                code_value_of(
                                    builder,
                                    builder.use("__read_code"),
                                    code_value_value(builder, builder.use("__read_place")),
                                ),
                                under,
                            ),
                            code_value_type(builder),
                        ),
                        builder.eresult_errors(code_value_type(builder), builder.use("__read_code")),
                    ),
                    builder.eresult_errors(code_value_type(builder), builder.use("__read_place")),
                ),
            ),
        ),
    )


def reference_read_in_method(builder, under, code_value, kind, result_inner_type):
    """Statement value: the place the borrow `code_value` denotes (`reference_read_eresult`); the errors leave the
    method."""
    return unwrap_method(builder, reference_read_eresult(builder, under, code_value, kind), result_inner_type)


def reference_write_eresult(builder, under, code_value, kind, value):
    """eresult(code): the place the mutable borrow `code_value` denotes replaced by `value` (the aspect's `write`: an
    error where the target cannot reach the place through the reference); the result is `code_value`'s code, then the
    store's. `code_value` is evaluated once."""
    return builder.module_builder.labeled(
        "__write",
        builder.sequence(
            builder.let("__write_input", code_value),
            builder.module_builder.return_to(
                "__write",
                builder.match_eresult(
                    _reference_call(
                        builder,
                        "write",
                        under,
                        as_reference(builder, under, builder.use("__write_input"), kind),
                        entry("value", value),
                    ),
                    "__write_code",
                    code_sequence(
                        builder, code_value_code(builder, builder.use("__write_input")), builder.use("__write_code")
                    ),
                    builder.eresult_errors(code_type(builder), builder.use("__write_code")),
                ),
            ),
        ),
    )


def _reference_materialize_expression(builder, under, code_value, kind):
    """eresult(cve): the borrow `code_value` as the target keeps it past the expression it was made in (the aspect's
    `materialize`: bound, passed, returned, stored or carried out of a block; an error for a reference the target
    cannot keep), a value of the reference type over `under` at `kind` whose code is `code_value`'s, then the
    materialization's. The library asks it at those points and nowhere else: an in-place use never materializes.
    `code_value` is evaluated once."""
    return builder.module_builder.labeled(
        "__materialize",
        builder.sequence(
            builder.let("__materialize_input", code_value),
            builder.module_builder.return_to(
                "__materialize",
                builder.match_eresult(
                    _reference_call(
                        builder,
                        "materialize",
                        under,
                        as_reference(builder, under, builder.use("__materialize_input"), kind),
                        entry("kind", reference_kind(builder, kind)),
                    ),
                    "__materialized",
                    builder.match_eresult(
                        code_sequence(
                            builder,
                            code_value_code(builder, builder.use("__materialize_input")),
                            code_value_code(builder, builder.use("__materialized")),
                        ),
                        "__materialize_code",
                        as_eresult(
                            builder,
                            code_value_of(
                                builder,
                                builder.use("__materialize_code"),
                                code_value_value(builder, builder.use("__materialized")),
                            ),
                            code_value_type(builder),
                        ),
                        builder.eresult_errors(code_value_type(builder), builder.use("__materialize_code")),
                    ),
                    builder.eresult_errors(code_value_type(builder), builder.use("__materialized")),
                ),
            ),
        ),
    )


def reference_materialize_in_method(builder, under, code_value, kind, type_, result_inner_type):
    """Statement value: the borrow `code_value` kept (`reference_materialize_eresult`) as a value of the borrow type
    `type_`; the errors leave the method."""
    return retag_in_method(
        builder,
        unwrap_method(builder, reference_materialize_eresult(builder, under, code_value, kind), result_inner_type),
        type_,
        result_inner_type,
    )


def use_in_method(builder, origin, path, kind, held, result_inner_type, what=""):
    """Statement value: the borrow check of a temporary `kind` use (host_use) by the holder of reservation `held` (an
    option), leaving the method on an error; `what` names the operation in the error."""
    return unwrap_method(
        builder,
        as_eresult(
            builder,
            host_call_record(
                builder,
                "host_use",
                entry("xx", xx(builder)),
                entry("loc", loc(builder)),
                entry("origin", origin),
                entry("path", path),
                entry("kind", kind),
                entry("held", held),
                entry("what", builder.string(what)),
            ),
            builder.module_builder.types_int_box(),
        ),
        result_inner_type,
    )


def wrap_in_method(builder, access_result, capability, origin, path, key, held, loans, result_inner_type):
    """Statement value: `host_wrap` of the access result `access_result`, given the accessed reference's provenance and
    the loans it holds (`loans`: a `lifetimes.call_of` result's, which the reference reached from it holds from here
    on)."""
    return unwrap_method(
        builder,
        as_eresult(
            builder,
            host_call_record(
                builder,
                "host_wrap",
                entry("xx", xx(builder)),
                entry("loc", loc(builder)),
                entry("access_result", access_result),
                entry("capability", capability),
                entry("origin", origin),
                entry("path", path),
                entry("key", key),
                entry("held", held),
                entry("loans", loans),
            ),
            code_value_type(builder),
        ),
        result_inner_type,
    )


def branch_check(builder, collector, others, object_, differs, message):
    """Statement of a binding's `merge` (the `others` being `object_` bindings): the first branch `o` (the other
    binding) for which `differs(o)` adds the error `message` to the expr_err list `collector`
    (`target_builder.gather_let`).
    """
    label = collector + "_branch_check"
    return builder.module_builder.labeled(
        label,
        builder.sequence(
            builder.foreach(
                others,
                "other",
                builder.if_only(
                    differs(reinterpret(builder, builder.use("other"), object_)),
                    target_builder.fail_collect(builder, collector, builder.module_builder.return_label(label))(
                        message
                    ),
                ),
            ),
        ),
    )


def inner_merge(builder, collector):
    """The statement of a binding's `merge` merging its inner binding with `inners` (`inners_let`): `merged`, a part of
    the expr_err list `collector` (`target_builder.part_option`; read it by `target_builder.part_value` after
    `target_builder.fail_gathered`).
    """
    return target_builder.part_option(
        builder,
        collector,
        "merged",
        binding_type(builder),
        lambda fail: [
            builder.let(
                "merged",
                target_builder.unwrap_or(
                    builder,
                    interface_call(
                        builder,
                        binding_type(builder),
                        "merge",
                        inner_field(builder, "inner"),
                        record_xx_loc(builder, entry("others", builder.use("inners"))),
                    ),
                    fail,
                ),
            )
        ],
    )


def inners_let(builder, others, object_):
    """Statements binding `inners`, the inner bindings of the `others` (`object_` bindings) of a binding's `merge`."""
    return [
        builder.let("inners", builder.list_new(binding_type(builder))),
        builder.foreach(
            others,
            "other",
            builder.push(
                builder.use("inners"),
                builder.call_method(reinterpret(builder, builder.use("other"), object_), "inner", builder.tuple()),
            ),
        ),
    ]


def field_statements(builder, label, name, read):
    """The statements of a const function's argument field part (`target_builder.part_option`): `<name>_code_value`, the
    field `name` of `fields`, which must have a value, then `read(fail)`; `label` names the function in the errors."""

    def statements(fail):
        return [
            builder.let(
                name + "_code_value",
                target_builder.unwrap_or(
                    builder, builder.call_method(builder.use("fields"), "get", builder.string(name)), fail
                ),
            ),
            builder.if_only(
                builder.not_(code_value_has_value(builder, builder.use(name + "_code_value"))),
                fail(label + ": " + name + " has no value"),
            ),
            *read(fail),
        ]

    return statements


def fail_result(builder, result_inner_type):
    """The `fail` of a method body (label `method`) returning an eresult of `result_inner_type`: its error result."""
    return target_builder.Fail(
        lambda message: return_method(
            builder,
            builder.eresult_error(
                result_inner_type, loc(builder), builder.string(message) if isinstance(message, str) else message
            ),
        ),
        lambda errors: return_method(builder, builder.eresult_errors(result_inner_type, errors)),
        True,
    )


def root_drop_eresult(builder, state, what):
    """The tracker's check that the root binding whose state is `state` (its own: the binding's handle no longer
    leads to it while it drops) may be dropped, moved or reassigned (`what`: a Python string or a string expression),
    an eresult."""
    return builder.call_method(
        tracker(builder),
        "root_drop",
        builder.record(
            entry("loc", loc(builder)),
            entry("state", state),
            entry("what", builder.string(what) if isinstance(what, str) else what),
        ),
    )


def root_drop_in_method(builder, state, what, result_inner_type):
    """Statement value: the tracker's check that the root binding whose state is `state` may be dropped, moved or
    reassigned (`what`)."""
    return unwrap_method(builder, root_drop_eresult(builder, state, what), result_inner_type)


def escape_refused(builder, type_):
    """values.atz's `escape` of a tracked reference of type `type_`: the error (a frame made by a coroutine's `new` or
    `init` would hold the borrow for as long as the frame lives, which nothing bounds)."""
    return builder.eresult_error(
        builder.tuple(),
        argument(builder, "loc"),
        builder.concatenate(
            builder.string(
                "borrow: a coroutine frame made by new or init can be spawned or stored, so it cannot hold this "
            ),
            type_description(builder, type_),
            builder.string(": await the coroutine in place (its call), which lends the borrow for the await"),
        ),
    )


def plain_refused(builder, owned, under):
    """The error text for a reference to an owned thing converted to its plain under type."""
    return builder.concatenate(
        builder.string("borrow: a reference to "),
        type_description(builder, owned),
        builder.string(" cannot become a plain "),
        type_description(builder, under),
        builder.string(
            " (the plain value could outlive the borrow): declare a ref or mut of the owned type there, or move() the"
        ),
        builder.string(" owner"),
    )


def is_raw_key(builder, key):
    """Whether the constkey `key` is the sys-only `raw` key (`raw_key`, a unique the sys surface exports: no other
    module can name the field)."""
    return builder.equal(
        key, builder.module_builder.as_(builder.lower(builder.use("raw_key")), builder.module_builder.types_constkey())
    )


def empty_path(builder):
    return builder.list_new(builder.module_builder.types_constkey())


def raw_method(builder, under, self_code_value, origin, path, held):
    """The sys key's `raw` method value of a reference to an owned thing (`borrow_raw` over the reference's
    provenance)."""
    return code_value_of(
        builder,
        code_none(builder, loc(builder)),
        builder.call(
            builder.eval_builtin("value_empty"),
            construct(
                builder,
                "borrow_raw",
                entry("under", under),
                entry("self", self_code_value),
                entry("origin", origin),
                entry("path", path),
                entry("held", held),
            ),
        ),
    )


def _borrow_raw(builder, out):
    """`borrow_raw`: the sys key's `raw` method of a reference to an owned thing. Its call is a shared use of the
    referent that yields the plain under value, unchecked from there on (nothing relates it to the owner any more): for
    a record field, a closure capture or a global typed as the raw pointer, whose holder keeps the owner alive while it
    is used. Besides a host import's argument it is the one way a reference becomes plain, so `raw` finds every such
    place."""
    false_value = builder.module_builder.as_(builder.boolean(False), bool_type(builder))
    self_type(
        builder,
        out,
        "borrow_raw",
        builder.concatenate(builder.string("raw of "), type_description(builder, inner_field(builder, "under"))),
        builder.aspect_dispatch(aspect_id(builder, "function")),
        false_value,
        cast_to_panic(builder),
        false_value,
        cast_to_panic(builder),
        false_value,
    )
    out.append(
        builder.implement_interface(
            builder.use("borrow_raw"),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    builder.let(
                        "__use",
                        use_in_method(
                            builder,
                            inner_field(builder, "origin"),
                            inner_field(builder, "path"),
                            borrow_kind(builder, False),
                            inner_field(builder, "held"),
                            code_value_type(builder),
                            "raw call",
                        ),
                    ),
                    _unreserve_call(builder, inner_field(builder, "origin"), inner_field(builder, "held")),
                    builder.return_(
                        ok_code_value(
                            builder,
                            retag_in_method(
                                builder,
                                inner_field(builder, "self"),
                                inner_field(builder, "under"),
                                code_value_type(builder),
                            ),
                        )
                    ),
                ),
            ),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )


def _borrow_unchecked(builder, out):
    """`unchecked_borrow`: the sys-only unchecked borrow type over the borrow type `borrow_type` (lifetimes_sys.atz's
    `unchecked(B)`): casting a plain value of `borrow_type`'s under type (one that does not drop: nothing would destroy
    it) to it yields the borrow, a fresh root nothing checks against (a pointer a foreign library hands out, a raw
    handle a sys layer keeps). Nothing else converts a plain value into a borrow, so above the sys layers every borrow
    is checked."""
    out.append(
        builder.implement_interface(
            builder.use("unchecked_borrow"),
            object_type(builder, "unchecked_borrow_interface"),
            entry("borrow_type", inner_field(builder, "borrow_type")),
        )
    )

    def under():
        return borrow_field(builder, inner_field(builder, "borrow_type"), "under")

    self_type(
        builder,
        out,
        "unchecked_borrow",
        builder.concatenate(
            builder.string("unchecked "), type_description(builder, inner_field(builder, "borrow_type"))
        ),
        dispatch(
            builder,
            [builder.lower(builder.use("unchecked_borrow_interface_id"))],
            builder.option_none(builder.module_builder.types_aspect()),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    is_equal(builder, xx(builder), under(), argument(builder, "source_type")),
                    builder.not_(
                        has_aspect_type(builder, xx(builder), argument(builder, "source_type"), drop_aspect(builder))
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                ok_code_value(
                    builder,
                    reference_make_in_method(
                        builder,
                        under(),
                        argument(builder, "cv"),
                        borrow_field(builder, inner_field(builder, "borrow_type"), "kind"),
                        inner_field(builder, "borrow_type"),
                        code_value_type(builder),
                    ),
                )
            ),
        ),
        builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "unchecked_borrow_interface"),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "borrow_type"),
                        aspect_call(
                            builder,
                            xx(builder),
                            argument(builder, "other"),
                            "unchecked_borrow_interface",
                            "borrow_type",
                        ),
                    ),
                )
            ),
        ),
    )


def delegate_field(builder, out, object_name, under, missing, wrap=None, prelude=(), read=None):
    """The field aspect of a wrapper or reference type `object_name` over its under type: the `prelude` statements first
    (keys the type answers itself, each ending the method with a return), then the under type's field over the
    value read as the under (`read(code_value)`, a statement value; retagged by default: a wrapper is its under's
    representation), the result through `wrap` (a reference gives it its provenance). `under()` names the under
    type; `missing` is the error when the under has no fields."""

    def result(result_value):
        return wrap(result_value) if wrap else result_value

    out.append(
        builder.implement_interface(
            builder.use(object_name),
            aspect_interface(builder, "field"),
            entry(
                "field",
                body(
                    builder,
                    *prelude,
                    builder.let(
                        "under_field", aspect_lookup(builder, xx(builder), under(), aspect_interface(builder, "field"))
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("under_field"), "is_some")),
                        return_method(builder, error_code_value(builder, loc(builder), missing)),
                    ),
                    builder.let(
                        "under_value",
                        (
                            retag_in_method(builder, argument(builder, "value"), under(), code_value_type(builder))
                            if read is None
                            else read(argument(builder, "value"))
                        ),
                    ),
                    builder.let(
                        "field_result",
                        unwrap_code_value_method(
                            builder,
                            interface_call(
                                builder,
                                aspect_interface(builder, "field"),
                                "field",
                                builder.field(builder.use("under_field"), "value"),
                                record_xx_loc(
                                    builder,
                                    entry("value", builder.use("under_value")),
                                    entry("key", argument(builder, "key")),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(ok_code_value(builder, result(builder.use("field_result")))),
                ),
            ),
        )
    )


def borrow_union_dispatch(builder, under, capability, origin, path, held, loans, owned=None, through=False):
    """A dispatch branch of a reference type: `match` on it, when its under type has a union aspect (else, with
    `owned`, an option of the owner type, when the owner has one: a borrowed owned union reads as its tuple), goes to
    a `borrow_union` over that aspect (resolved here, where the context is at hand) carrying the reference's provenance.
    `through`: the reference is a borrow (the pointer to an `under` place, which the match reads), else it is the
    under's representation (an owned root's reference, read in place).
    """
    union_interface = aspect_interface(builder, "union")
    owner_has = (
        and_bool(
            builder,
            has_owned(builder, owned),
            has_aspect_type(builder, xx(builder), builder.field(owned, "value"), union_interface),
        )
        if owned is not None
        else builder.module_builder.as_(builder.boolean(False), bool_type(builder))
    )
    inner = (
        builder.if_else(
            has_aspect_type(builder, xx(builder), under, union_interface),
            aspect_of_type(builder, xx(builder), under, union_interface),
            aspect_of_type(builder, xx(builder), builder.field(owned, "value"), union_interface),
        )
        if owned is not None
        else aspect_of_type(builder, xx(builder), under, union_interface)
    )
    return (
        and_bool(
            builder,
            builder.equal(argument(builder, "key"), aspect_id(builder, "union")),
            or_bool(builder, has_aspect_type(builder, xx(builder), under, union_interface), owner_has),
        ),
        builder.option_some(
            builder.module_builder.types_aspect(),
            construct(
                builder,
                "borrow_union",
                entry("inner", inner),
                entry(
                    "through",
                    (
                        builder.option_some(eval_type(builder), under)
                        if through
                        else builder.option_none(eval_type(builder))
                    ),
                ),
                entry("capability", capability),
                entry("origin", origin),
                entry("path", path),
                entry("held", held),
                entry("loans", loans),
            ),
        ),
    )


def _payload_in_place(builder, wrapped):
    """The payload reference `wrapped` (host_wrap's result, a variable) of a `match` on a reference, read in place: a
    borrow is marked a payload (`borrow_type`'s `payload`), so the case binds it as a reborrow of the matched place
    (Rust's `match &slot { Some(h) => .. }` binding `h: &P`, `&mut P` through a mutable place: no root of its own,
    `borrow_binding`'s `alias`), which the arm can yield; a reference to an element view (elem_view.atz: a payload whose
    parts drop, read in place in the matched union's storage) is declared too, so the case binds it as the borrow it is:
    a view is never copied out. Any other payload is `wrapped` as it is."""
    wrapped_type = code_value_value_type(builder, wrapped)
    return builder.if_else(
        has_aspect(builder, xx(builder), wrapped_type, "borrow_type_interface"),
        retag(
            builder,
            wrapped,
            borrow_type(
                builder,
                borrow_field(builder, wrapped_type, "kind"),
                borrow_field(builder, wrapped_type, "under"),
                borrow_field(builder, wrapped_type, "owned"),
                or_bool(
                    builder,
                    borrow_field(builder, wrapped_type, "declared"),
                    has_aspect_type(
                        builder,
                        xx(builder),
                        borrow_field(builder, wrapped_type, "under"),
                        _view_interface(builder),
                    ),
                ),
                borrow_field(builder, wrapped_type, "origin"),
                borrow_field(builder, wrapped_type, "path"),
                borrow_field(builder, wrapped_type, "held"),
                level=borrow_field(builder, wrapped_type, "level"),
                loans=borrow_field(builder, wrapped_type, "loans"),
                payload=builder.boolean(True),
            ),
        ),
        wrapped,
    )


def _borrow_union_implementation(builder, out):
    """`borrow_union`: the union aspect (`match`) of a reference: the under type's aspect `inner` over the base read as
    the under (a borrow's place: `through`, the type it points at; else as it is: the under type reads it in place),
    the extracted payload given the reference's provenance at `*` (a payload read in place as an element view bound
    as that borrow: `_payload_in_place`).
    """

    def base_statements():
        """Statements binding `base_dereferenced`, the base read as the under: a borrow's place (the dereference's code
        alone in `base_dereferenced`: the base's own code is the match's), else the base as it is; `aspect_base` the
        base the under's aspect reads."""
        return [
            builder.let(
                "base_dereferenced",
                builder.if_else(
                    builder.field(inner_field(builder, "through"), "is_some"),
                    reference_read_in_method(
                        builder,
                        builder.field(inner_field(builder, "through"), "value"),
                        code_value_of(
                            builder,
                            code_none(builder, loc(builder)),
                            code_value_value(builder, argument(builder, "base")),
                        ),
                        inner_field(builder, "capability"),
                        code_value_type(builder),
                    ),
                    argument(builder, "base"),
                ),
            ),
            # the base the under's aspect reads: a borrow's place without the dereference's code (the result is
            # preceded by it, `after_deref`: an aspect may carry its base's code into its result or not)
            builder.let(
                "aspect_base",
                builder.if_else(
                    builder.field(inner_field(builder, "through"), "is_some"),
                    code_value_of(
                        builder,
                        code_none(builder, loc(builder)),
                        code_value_value(builder, builder.use("base_dereferenced")),
                    ),
                    builder.use("base_dereferenced"),
                ),
            ),
        ]

    def after_deref(result_value):
        """The result `result_value` (a variable: it is read twice) after the dereference's code (none for a base as it
        is)."""
        return builder.if_else(
            builder.field(inner_field(builder, "through"), "is_some"),
            code_value_of(
                builder,
                unwrap_method(
                    builder,
                    code_sequence(
                        builder,
                        code_value_code(builder, builder.use("base_dereferenced")),
                        code_value_code(builder, result_value),
                    ),
                    code_value_type(builder),
                ),
                code_value_value(builder, result_value),
            ),
            result_value,
        )

    def call(method):
        return unwrap_code_value_method(
            builder,
            interface_call(
                builder,
                aspect_interface(builder, "union"),
                method,
                inner_field(builder, "inner"),
                record_xx_loc(
                    builder,
                    entry("base", builder.use("aspect_base")),
                    entry("variant_index", argument(builder, "variant_index")),
                ),
            ),
        )

    out.append(
        builder.implement_interface(
            builder.use("borrow_union"),
            aspect_interface(builder, "union"),
            entry(
                "variants",
                interface_call_no_argument(
                    builder, aspect_interface(builder, "union"), "variants", inner_field(builder, "inner")
                ),
            ),
            entry(
                "test",
                body(
                    builder,
                    *base_statements(),
                    builder.let("result", call("test")),
                    builder.return_(ok_code_value(builder, after_deref(builder.use("result")))),
                ),
            ),
            entry(
                "extract",
                body(
                    builder,
                    *base_statements(),
                    builder.let("extracted", call("extract")),
                    builder.let("result", after_deref(builder.use("extracted"))),
                    builder.let(
                        "wrapped",
                        wrap_in_method(
                            builder,
                            builder.use("result"),
                            inner_field(builder, "capability"),
                            inner_field(builder, "origin"),
                            inner_field(builder, "path"),
                            builder.string_constant("*"),
                            inner_field(builder, "held"),
                            inner_field(builder, "loans"),
                            code_value_type(builder),
                        ),
                    ),
                    builder.return_(ok_code_value(builder, _payload_in_place(builder, builder.use("wrapped")))),
                ),
            ),
        )
    )


def _host_functions(builder, out):
    def xx_loc_fields():
        return [entry("xx", builder.types_expr_context()), entry("loc", builder.types_loc())]

    function_definition(
        builder,
        out,
        TARGET,
        "host_concatenate",
        builder.record(*xx_loc_fields(), entry("first", code_type(builder)), entry("second", code_type(builder))),
        code_type(builder),
    )
    function_fails(builder, "host_concatenate")
    function_implementation(
        builder,
        out,
        "host_concatenate",
        body(
            builder,
            builder.if_only(
                builder.not_(is_target_code(builder, argument(builder, "first"))),
                return_method(builder, argument(builder, "second")),
            ),
            builder.if_only(
                builder.not_(is_target_code(builder, argument(builder, "second"))),
                return_method(builder, argument(builder, "first")),
            ),
            builder.return_(
                must(
                    builder,
                    interface_call(
                        builder,
                        builder.module_builder.eval_target(),
                        "seq",
                        builder.field(xx(builder), "target"),
                        builder.record(
                            entry("loc", loc(builder)),
                            entry(
                                "entries",
                                builder.list_new(
                                    code_type(builder), argument(builder, "first"), argument(builder, "second")
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )

    # host_use({xx, loc, origin, path, kind, held, what}): a temporary `kind` use of a reference holding reservation
    # `held` (an option): checked against the other live borrows of its root when it has one.
    function_definition(
        builder,
        out,
        TARGET,
        "host_use",
        builder.record(
            *xx_loc_fields(),
            entry("origin", optional_origin_type(builder)),
            entry("path", path_type(builder)),
            entry("kind", borrow_kind_type(builder)),
            entry("held", optional_int_type(builder)),
            entry("what", builder.module_builder.types_string()),
        ),
        int_type(builder),
    )
    function_fails(builder, "host_use", boxed=builder.module_builder.types_int_box())
    function_implementation(
        builder,
        out,
        "host_use",
        body(
            builder,
            builder.if_only(
                builder.not_(has_origin(builder, argument(builder, "origin"))),
                return_method(builder, builder.int_of(0)),
            ),
            builder.return_(
                must(
                    builder,
                    builder.call_method(
                        tracker(builder),
                        "use_check",
                        builder.record(
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            # resolved in the body's current context: a reference made before a fork is used
                            # inside a branch against that branch's state, never the state it was made in
                            entry("root", origin_root(builder, argument(builder, "origin"))),
                            entry("path", argument(builder, "path")),
                            entry("kind", argument(builder, "kind")),
                            entry("except", argument(builder, "held")),
                            entry("via", origin_via(builder, argument(builder, "origin"))),
                            entry("what", argument(builder, "what")),
                        ),
                    ),
                )
            ),
        ),
    )
    # host_wrap({xx, loc, r, cap, origin, path, key, held, loans}): the result `r` of a field access, element
    # access or match on a reference, given the reference's provenance: a bound method becomes a tracked method
    # (`borrow_method`), a borrow place a reference at the path extended by `key` (its kind narrowed to `capability`),
    # any other dynamic place a plain reference at that path (an owned part a borrow of its owner at the path), a
    # dynamic temporary that drops an error (a borrow needs a place), else itself (a constant stays what it is, a
    # temporary that does not drop is a plain value). A reference to a place with a root holds a reservation from here
    # on, derived from the accessed reference's (`held`, ended here: a chain of accesses narrows one reservation to the
    # part reached) or new for a root's own reference (an owned binding's). The loans the accessed
    # reference holds (`loans`: a `lifetimes.call_of` result's, consumed by the access) are the result's when it is a
    # reference (or a tracked method), ending where it ends (consumed, assigned through, bound, dropped), and end here
    # when it is a plain value (a match arm binding nothing ends them in that arm: a payload-less variant's payload is
    # a unit value). Every result is a value (field and element accessors, borrow-returning methods and union
    # `extract` all yield one): one without is a static error.
    out.append(
        builder.let(
            "host_wrap_argument",
            builder.record(
                *xx_loc_fields(),
                entry("access_result", code_value_type(builder)),
                entry("capability", borrow_kind_type(builder)),
                entry("origin", optional_origin_type(builder)),
                entry("path", path_type(builder)),
                entry("key", builder.module_builder.types_constkey()),
                entry("held", optional_int_type(builder)),
                entry("loans", builder.list_type(loan_type(builder))),
            ),
        )
    )
    function_definition(builder, out, TARGET, "host_wrap", builder.use("host_wrap_argument"), code_value_type(builder))
    function_fails(builder, "host_wrap")

    def hold(tracked, path):
        """Expression (in host_wrap): `hold_expression`, the failing host function `host_wrap_hold` over host_wrap's
        argument."""
        return host_call_record(
            builder,
            "host_wrap_hold",
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("wrap", builder.use("arg")),
            entry("tracked", tracked),
            entry("path", path),
        )

    def hold_expression(tracked, path, wrapped):
        """Expression (in host_wrap): the reservation the wrapped reference holds when it would bind tracked (`tracked`)
        and has a root: a new one derived from the one passed in (tracker `derive`: a shared stake on the access's
        path `path`; the loans the reference holds, a block landing's other roots, stay its as they are), which ends
        (the reference it came from is consumed by this access, so what stays reserved is only the part reached);
        otherwise none, and the one passed in ends (a plain result is a copy nothing checks). `wrapped(name)` reads
        host_wrap's argument field `name`.
        """
        return builder.if_else(
            and_bool(
                builder,
                tracked,
                and_bool(
                    builder,
                    has_origin(builder, wrapped("origin")),
                    _is_dynamic(builder, wrapped("access_result")),
                ),
            ),
            builder.module_builder.labeled(
                "hold_new",
                builder.sequence(
                    builder.let("__hold_id", builder.call_method(tracker(builder), "next_id", builder.tuple())),
                    builder.let(
                        "__hold_derive",
                        must(
                            builder,
                            builder.call_method(
                                tracker(builder),
                                "derive",
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("root", origin_root(builder, wrapped("origin"))),
                                    entry("from", wrapped("held")),
                                    entry("id", builder.use("__hold_id")),
                                    entry("path", path),
                                    entry("kind", borrow_kind(builder, False)),
                                    entry("extension", _path_add(builder, empty_path(builder), wrapped("key"))),
                                    entry("how", builder.string("reached")),
                                ),
                            ),
                        ),
                    ),
                    _unreserve_call(builder, wrapped("origin"), wrapped("held")),
                    builder.module_builder.return_to(
                        "hold_new", builder.option_some(int_type(builder), builder.use("__hold_id"))
                    ),
                ),
            ),
            builder.module_builder.labeled(
                "hold_none",
                builder.sequence(
                    _unreserve_call(builder, wrapped("origin"), wrapped("held")),
                    builder.module_builder.return_to("hold_none", builder.option_none(int_type(builder))),
                ),
            ),
        )

    def not_place_error():
        """Statement (in host_wrap): the error for an owned result (`result_type` its owner type) that is not a place (a
        borrow-result method's body yielding an owned value by value, a temporary): a borrow needs a place. Asked
        (`reference_is_place`) before `make`, whose own errors are then the target's refusals."""
        return target_builder.fail_error(
            builder,
            loc(builder),
            builder.concatenate(
                builder.string("borrow: "),
                type_description(builder, builder.use("result_type")),
                builder.string(" reached through a reference is not a place (a temporary): a borrow needs a place"),
            ),
        )

    def need_place(under):
        return builder.if_only(
            builder.not_(reference_is_place(builder, under, argument(builder, "access_result"))), not_place_error()
        )

    function_definition(
        builder,
        out,
        TARGET,
        "host_wrap_hold",
        builder.record(
            *xx_loc_fields(),
            entry("wrap", builder.use("host_wrap_argument")),
            entry("tracked", bool_type(builder)),
            entry("path", path_type(builder)),
        ),
        optional_int_type(builder),
    )
    function_fails(builder, "host_wrap_hold")
    function_implementation(
        builder,
        out,
        "host_wrap_hold",
        body(
            builder,
            builder.return_(
                hold_expression(
                    argument(builder, "tracked"),
                    argument(builder, "path"),
                    lambda name: argument(builder, "wrap", name),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_wrap",
        body(
            builder,
            # every access result is a value (a payload-less variant's payload is a unit value)
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "access_result"))),
                builder.module_builder.panic(builder.string("lifetimes.host_wrap: an access result without a value")),
            ),
            builder.let("result_type", code_value_value_type(builder, argument(builder, "access_result"))),
            builder.let("access_path", _path_add(builder, argument(builder, "path"), argument(builder, "key"))),
            # A dynamic result is a part of the referenced place, whatever the reference's provenance (reached from a
            # root, or through a reference without one: a `lifetimes.call_of` result, a level reference's view, an
            # unchecked borrow): what is a place becomes a reference to it at the access's kind, so nothing is
            # assigned through a shared reference and nothing mutable is reached untracked.
            builder.let("reached", _is_dynamic(builder, argument(builder, "access_result"))),
            builder.if_only(
                has_aspect_type(builder, xx(builder), builder.use("result_type"), _method_kind_interface(builder)),
                return_method(
                    builder,
                    code_value_of(
                        builder,
                        code_value_code(builder, argument(builder, "access_result")),
                        builder.call(
                            builder.eval_builtin("value_empty"),
                            construct(
                                builder,
                                "borrow_method",
                                entry(
                                    "method_code_value",
                                    code_value_of(
                                        builder,
                                        code_none(builder, loc(builder)),
                                        code_value_value(builder, argument(builder, "access_result")),
                                    ),
                                ),
                                entry("capability", argument(builder, "capability")),
                                entry("origin", argument(builder, "origin")),
                                entry("path", argument(builder, "path")),
                                entry("held", argument(builder, "held")),
                                entry("loans", argument(builder, "loans")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                has_aspect(builder, xx(builder), builder.use("result_type"), "borrow_type_interface"),
                builder.sequence(
                    builder.let("result_kind", borrow_field(builder, builder.use("result_type"), "kind")),
                    builder.let(
                        "access_kind", kind_min(builder, argument(builder, "capability"), builder.use("result_kind"))
                    ),
                    builder.let(
                        "held_borrow",
                        hold(
                            or_bool(
                                builder,
                                borrow_field(builder, builder.use("result_type"), "declared"),
                                has_owned(builder, borrow_field(builder, builder.use("result_type"), "owned")),
                            ),
                            builder.use("access_path"),
                        ),
                    ),
                    return_method(
                        builder,
                        retag(
                            builder,
                            argument(builder, "access_result"),
                            borrow_type(
                                builder,
                                builder.use("access_kind"),
                                borrow_field(builder, builder.use("result_type"), "under"),
                                borrow_field(builder, builder.use("result_type"), "owned"),
                                builder.boolean(False),
                                argument(builder, "origin"),
                                builder.use("access_path"),
                                builder.use("held_borrow"),
                                loans=argument(builder, "loans"),
                            ),
                        ),
                    ),
                ),
            ),
            # An owned value reached from a root (a field of an owned type through a borrow of its record) is a
            # borrow of that owner at the path: it reads as the owner's under, assigning it is the owner type's
            # assignment, and it never binds as a copy.
            builder.if_only(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), builder.use("result_type"), "owner_interface"),
                    builder.use("reached"),
                ),
                builder.sequence(
                    need_place(
                        aspect_call(builder, xx(builder), builder.use("result_type"), "owner_interface", "under")
                    ),
                    builder.let("held_owned", hold(builder.boolean(True), builder.use("access_path"))),
                    return_method(
                        builder,
                        retag(
                            builder,
                            must(
                                builder,
                                reference_make_call(
                                    builder,
                                    aspect_call(
                                        builder, xx(builder), builder.use("result_type"), "owner_interface", "under"
                                    ),
                                    argument(builder, "access_result"),
                                    argument(builder, "capability"),
                                ),
                            ),
                            borrow_type(
                                builder,
                                argument(builder, "capability"),
                                aspect_call(
                                    builder, xx(builder), builder.use("result_type"), "owner_interface", "under"
                                ),
                                builder.option_some(eval_type(builder), builder.use("result_type")),
                                builder.boolean(False),
                                argument(builder, "origin"),
                                builder.use("access_path"),
                                builder.use("held_owned"),
                                loans=argument(builder, "loans"),
                            ),
                        ),
                    ),
                ),
            ),
            # A reference to an owned binding reached from a root (`owner_reference_interface`: a part of an owned
            # record read through a reference to it, the payload of a borrowed union) is a borrow of that owner at the
            # path: the owner's destroy takes the whole, so nothing moves out of it through the reference.
            builder.if_only(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), builder.use("result_type"), "owner_reference_interface"),
                    builder.use("reached"),
                ),
                builder.sequence(
                    builder.let(
                        "owner_type",
                        aspect_call(
                            builder, xx(builder), builder.use("result_type"), "owner_reference_interface", "owner"
                        ),
                    ),
                    need_place(
                        aspect_call(builder, xx(builder), builder.use("owner_type"), "owner_interface", "under")
                    ),
                    builder.let("held_owner_reference", hold(builder.boolean(True), builder.use("access_path"))),
                    return_method(
                        builder,
                        retag(
                            builder,
                            must(
                                builder,
                                reference_make_call(
                                    builder,
                                    aspect_call(
                                        builder, xx(builder), builder.use("owner_type"), "owner_interface", "under"
                                    ),
                                    argument(builder, "access_result"),
                                    argument(builder, "capability"),
                                ),
                            ),
                            borrow_type(
                                builder,
                                argument(builder, "capability"),
                                aspect_call(
                                    builder, xx(builder), builder.use("owner_type"), "owner_interface", "under"
                                ),
                                builder.option_some(eval_type(builder), builder.use("owner_type")),
                                builder.boolean(False),
                                argument(builder, "origin"),
                                builder.use("access_path"),
                                builder.use("held_owner_reference"),
                                loans=argument(builder, "loans"),
                            ),
                        ),
                    ),
                ),
            ),
            # Any other dynamic place reached from a root is a place of it: a plain reference to it at the path (its
            # address), holding a shared reservation of the place until it is consumed (a derived borrow of a plain
            # heap element: `v.at(0) = { v.push(1); 5 }` is refused, the push would move the place); a temporary (a
            # value computed or loaded from it) that does not drop is a plain value (the aspect's `is_place` is
            # false), as is a constant; a place the target refuses to reference at `capability` is `make`'s error.
            builder.let(
                "__reference_place",
                builder.if_else(
                    and_bool(
                        builder,
                        and_bool(builder, builder.use("reached"), has_reference(builder, builder.use("result_type"))),
                        and_bool(
                            builder,
                            _is_dynamic(builder, argument(builder, "access_result")),
                            reference_is_place(builder, builder.use("result_type"), argument(builder, "access_result")),
                        ),
                    ),
                    builder.option_some(
                        code_value_type(builder),
                        must(
                            builder,
                            reference_make_call(
                                builder,
                                builder.use("result_type"),
                                argument(builder, "access_result"),
                                argument(builder, "capability"),
                            ),
                        ),
                    ),
                    builder.option_none(code_value_type(builder)),
                ),
            ),
            builder.if_only(
                builder.field(builder.use("__reference_place"), "is_some"),
                builder.sequence(
                    builder.let("held_place", hold(builder.boolean(True), builder.use("access_path"))),
                    return_method(
                        builder,
                        retag(
                            builder,
                            builder.field(builder.use("__reference_place"), "value"),
                            borrow_type(
                                builder,
                                argument(builder, "capability"),
                                builder.use("result_type"),
                                builder.option_none(eval_type(builder)),
                                builder.boolean(False),
                                argument(builder, "origin"),
                                builder.use("access_path"),
                                builder.use("held_place"),
                                loans=argument(builder, "loans"),
                            ),
                        ),
                    ),
                ),
            ),
            # A temporary reached through a reference (a value computed or loaded from a place; with a root or
            # without one) whose type drops would be a copy of what the referent owns: a borrow of it needs a place. A
            # level reference (lifetimes.atz's `level_type_interface`) is plain data, the pointer: its copy is a plain
            # value (only its binding counts as live).
            builder.if_only(
                and_bool(
                    builder,
                    _is_dynamic(builder, argument(builder, "access_result")),
                    and_bool(
                        builder,
                        has_aspect_type(builder, xx(builder), builder.use("result_type"), drop_aspect(builder)),
                        builder.not_(
                            has_aspect_type(
                                builder,
                                xx(builder),
                                builder.use("result_type"),
                                lowered_object_type(builder, "level_type_interface"),
                            )
                        ),
                    ),
                ),
                target_builder.fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("borrow: a temporary "),
                        type_description(builder, builder.use("result_type")),
                        builder.string(
                            " (which drops) reached through a reference is not a place: a borrow needs a place"
                        ),
                    ),
                ),
            ),
            # a plain value: nothing reached from the reference outlives the access
            _unreserve_call(builder, argument(builder, "origin"), argument(builder, "held")),
            loans_release(builder, argument(builder, "loans")),
            builder.return_(argument(builder, "access_result")),
        ),
    )


def same_set(builder, first_set, second_set):
    """Whether two lifetime sets are the same set (by identity)."""
    return builder.equal(
        builder.call_method(first_set, "id", builder.tuple()), builder.call_method(second_set, "id", builder.tuple())
    )


def is_borrow_type(builder, type_):
    """Whether `type_` is a borrow type (`_is_borrow_type_expression`), the host function `host_is_borrow_type`."""
    return host_call_record(builder, "host_is_borrow_type", entry("xx", xx(builder)), entry("type", type_))


def _is_borrow_type_expression(builder, type_):
    """Whether `type_` is a borrow type (`borrow_type`) itself, by its identity: a type delegating its aspects to a
    borrow type (a target's slot type over a returned reference) answers `borrow_type_interface` but is not one, and
    casts to it must store.
    """
    identity_interface = builder.lower(builder.field(builder.use("values"), "identity_aspect"))
    return and_bool(
        builder,
        has_aspect_type(builder, xx(builder), type_, identity_interface),
        builder.equal(
            interface_call_no_argument(
                builder, identity_interface, "identity", aspect_of_type(builder, xx(builder), type_, identity_interface)
            ),
            lower_use(builder, "borrow_type_identity_id"),
        ),
    )


def is_borrow_type_of(builder, destination, under):
    """Whether `destination` is a borrow type (`borrow_type`) over `under`."""
    return and_bool(
        builder,
        is_borrow_type(builder, destination),
        is_equal(builder, xx(builder), under, borrow_field(builder, destination, "under")),
    )


def _borrow_type_implementation(builder, out):
    """`borrow_type`: a reference of a kind (0 shared, 1 mutable) to a value of type `under` (`owned` its owned type
    when it has one: assigning through the reference then destroys the old value), with its provenance when it has one
    (`origin`: the root binding's reference and the `path` down from it). `declared` marks a type written as such
    (`destructor.ref/mut`, a cast, a container's pointee type), which binds as a tracked borrow; a reference derived
    from another (a field, an element) must be cast to a kind before it binds, unless it is plain (no owned type), which
    binds a copy. A plain value of the under type never converts to one (borrows come only from owned values; the sys
    layers' `unchecked_borrow` makes a raw pointer or host handle a borrow). Its value is the pointer to the place
    (`ref_type`). `held` is the reservation the reference holds while it is a value (an option): a borrow of its place
    (shared for one a load makes, of the cast's kind for one a cast makes) that refuses conflicting uses and borrows by
    others, made where the reference is (host_wrap, loading a borrow binding, a cast), derived down a chain of accesses
    and casts (tracker `derive`), and ended when the value is consumed (`consume_dynamic`), converted (a cast), bound
    (the binding borrows at its kind under its own id) or dropped. The tracker owns what a reservation covers: a block
    landing's covers every arrival's root (`land`), while its type names one root (the landing's join, its `merge`
    below: the first rooted arrival's provenance under a fresh reservation at the lesser kind, which every arrival's
    cast to it joins). Its own uses are checked against the other borrows: a mutable use through the reference is
    allowed while only its reservation stands (two-phase).
    """
    bind_result_type = builder.module_builder.types_bind_result()
    fields = [
        ("kind", borrow_kind_type(builder)),
        ("under", eval_type(builder)),
        ("owned", optional_type_type(builder)),
        ("declared", bool_type(builder)),
        ("origin", optional_origin_type(builder)),
        ("path", path_type(builder)),
        ("held", optional_int_type(builder)),
        ("level", optional_input_output_level_type(builder)),
        ("loans", builder.list_type(loan_type(builder))),
        ("payload", bool_type(builder)),
    ]
    out.append(
        builder.implement_interface(
            builder.use("borrow_type"),
            object_type(builder, "borrow_type_interface"),
            *[entry(field_name, inner_field(builder, field_name)) for field_name, _ in fields],
        )
    )
    xx_type = builder.types_expr_context()
    destination_argument = builder.record(entry("xx", xx_type), entry("dest_type", eval_type(builder)))
    for name in ["destination_names", "destination_holds", "destination_lends"]:
        function_definition(builder, out, TARGET, "host_borrow_" + name, destination_argument, bool_type(builder))
    function_definition(
        builder,
        out,
        TARGET,
        "host_borrow_land",
        builder.record(
            entry("xx", xx_type),
            entry("loc", builder.types_loc()),
            entry("inner", builder.use("borrow_type_inner")),
            entry("dest_type", eval_type(builder)),
        ),
        builder.call(builder.module_builder.types_eresult(), builder.tuple()),
    )

    def under():
        return inner_field(builder, "under")

    def use_(kind, result_inner_type, what=""):
        return use_in_method(
            builder,
            inner_field(builder, "origin"),
            inner_field(builder, "path"),
            kind,
            inner_field(builder, "held"),
            result_inner_type,
            what,
        )

    def release():
        """Statement: the reservation ends (the value is consumed, converted, bound or dropped)."""
        return _unreserve_call(builder, inner_field(builder, "origin"), inner_field(builder, "held"))

    def release_to(destination):
        """Statements of a conversion to `destination`: the reservation ends, and the loans too when `destination` is a
        function's output (the value leaves the function: its loans are on the function's own bindings; the caller's
        call registers its own on the arguments)."""
        return builder.sequence(
            release(),
            builder.if_only(
                and_bool(
                    builder,
                    is_borrow_type(builder, destination),
                    is_output(builder, borrow_field(builder, destination, "level")),
                ),
                loans_release(builder, inner_field(builder, "loans")),
            ),
        )

    def release_all():
        """Statements: the reservation and the loans end (the value is dropped, or consumed as a plain value: a
        conversion to the under, a host import's argument, an assignment through it, a dynamic operand)."""
        return builder.sequence(
            builder.let(
                "__released_all",
                host_call_record(
                    builder,
                    "host_release_all",
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("origin", inner_field(builder, "origin")),
                    entry("held", inner_field(builder, "held")),
                    entry("loans", inner_field(builder, "loans")),
                ),
            )
        )

    def same_borrow_type(other):
        """Whether `other` is a borrow type of this kind over this under (its provenance aside)."""
        return and_bool(
            builder,
            is_borrow_type(builder, other),
            and_bool(
                builder,
                kind_equal(builder, inner_field(builder, "kind"), borrow_field(builder, other, "kind")),
                and_bool(
                    builder,
                    builder.equal(
                        has_owned(builder, inner_field(builder, "owned")),
                        has_owned(builder, borrow_field(builder, other, "owned")),
                    ),
                    is_equal(builder, xx(builder), under(), borrow_field(builder, other, "under")),
                ),
            ),
        )

    def derived_held(kind):
        """The reservation a borrow of `kind` derived from this reference by a cast holds (tracker `derive`: a stake
        on this reference's path of its root at the cast's kind; its loans stay as they are; none for a reference
        with no root). The source's own ends as the derived one takes over (`release_to`): the derived borrow exists
        as a value from the cast on, so until it is consumed the root is not used in a way it excludes (`f(m as mut,
        marker(m))` with `m` a borrow binding). In a method yielding an eresult of a code value."""
        return builder.if_else(
            has_origin(builder, inner_field(builder, "origin")),
            builder.sequence(
                builder.let("__dh", builder.call_method(tracker(builder), "next_id", builder.tuple())),
                builder.let(
                    "__dhr",
                    unwrap_code_value_method(
                        builder,
                        builder.call_method(
                            tracker(builder),
                            "derive",
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("root", origin_root(builder, inner_field(builder, "origin"))),
                                entry("from", inner_field(builder, "held")),
                                entry("id", builder.use("__dh")),
                                entry("path", inner_field(builder, "path")),
                                entry("kind", kind),
                                entry("extension", empty_path(builder)),
                                entry("how", builder.string("cast")),
                            ),
                        ),
                    ),
                ),
                builder.return_(builder.option_some(int_type(builder), builder.use("__dh"))),
            ),
            builder.option_none(int_type(builder)),
        )

    def reborrow(kind, declared):
        return borrow_type(
            builder,
            kind,
            under(),
            inner_field(builder, "owned"),
            declared,
            inner_field(builder, "origin"),
            inner_field(builder, "path"),
            derived_held(kind),
            loans=inner_field(builder, "loans"),
        )

    def destination_names():
        return host_call_record(
            builder,
            "host_borrow_destination_names",
            entry("xx", xx(builder)),
            entry("dest_type", argument(builder, "dest_type")),
        )

    def destination_names_expression():
        """Whether `dest_type` is a borrow type naming a reservation: another value's type, the landing of a block
        (its join, `merge`)."""
        return and_bool(
            builder,
            is_borrow_type(builder, argument(builder, "dest_type")),
            builder.field(borrow_field(builder, argument(builder, "dest_type"), "held"), "is_some"),
        )

    def destination_holds():
        return host_call_record(
            builder,
            "host_borrow_destination_holds",
            entry("xx", xx(builder)),
            entry("dest_type", argument(builder, "dest_type")),
        )

    def destination_holds_expression():
        """Whether `dest_type` is a block's landing holding the reservation it names: a join over a rooted arrival
        with no carried level (`merge`: a fresh reservation every arrival's cast joins), or a carried value's type
        (`carry_aspect`: a reference with a root and no carried level, holding the borrow registered as it left). A
        reference carrying a level is not carried (what it borrows lives in the caller, so it may outlive a root the
        block drops, a borrow binding it was reached through): its reservation ends at the landing."""
        return and_bool(
            builder,
            destination_names(),
            and_bool(
                builder,
                has_origin(builder, borrow_field(builder, argument(builder, "dest_type"), "origin")),
                builder.not_(
                    builder.field(
                        carried_level(
                            builder,
                            borrow_field(builder, argument(builder, "dest_type"), "origin"),
                            borrow_field(builder, argument(builder, "dest_type"), "level"),
                        ),
                        "is_some",
                    )
                ),
            ),
        )

    def destination_lends():
        return host_call_record(
            builder,
            "host_borrow_destination_lends",
            entry("xx", xx(builder)),
            entry("dest_type", argument(builder, "dest_type")),
        )

    def destination_lends_expression():
        """Whether `dest_type` is a block's landing (or another value's type) whose loans carry: one holding no
        reservation of its own (no root: a lifetime function's result) but loans, named by its type."""
        destination = argument(builder, "dest_type")
        return and_bool(
            builder,
            is_borrow_type(builder, destination),
            and_bool(
                builder,
                builder.not_(builder.field(borrow_field(builder, destination, "held"), "is_some")),
                builder.not_(
                    builder.equal(builder.field(borrow_field(builder, destination, "loans"), "len"), builder.int_of(0))
                ),
            ),
        )

    def rooted():
        """Whether this reference holds a reservation on its root (a borrow a landing joins)."""
        return and_bool(
            builder,
            has_origin(builder, inner_field(builder, "origin")),
            builder.field(inner_field(builder, "held"), "is_some"),
        )

    def same_held():
        """Whether this reference holds what `dest_type` names (a value converted to its own type again; a lending
        arrival at the join that kept its loans): the reservation, or (holding none) the loans (the first loan's id: a
        loan's id is one value's)."""
        destination = argument(builder, "dest_type")
        return or_bool(
            builder,
            and_bool(
                builder,
                destination_holds(),
                and_bool(
                    builder,
                    builder.field(inner_field(builder, "held"), "is_some"),
                    builder.equal(
                        builder.field(inner_field(builder, "held"), "value"),
                        builder.field(borrow_field(builder, destination, "held"), "value"),
                    ),
                ),
            ),
            and_bool(
                builder,
                destination_lends(),
                and_bool(
                    builder,
                    builder.not_(builder.field(inner_field(builder, "held"), "is_some")),
                    and_bool(
                        builder,
                        builder.not_(
                            builder.equal(builder.field(inner_field(builder, "loans"), "len"), builder.int_of(0))
                        ),
                        builder.equal(
                            builder.field(
                                builder.call_method(inner_field(builder, "loans"), "get", builder.int_of(0)), "id"
                            ),
                            builder.field(
                                builder.call_method(
                                    borrow_field(builder, destination, "loans"), "get", builder.int_of(0)
                                ),
                                "id",
                            ),
                        ),
                    ),
                ),
            ),
        )

    def landing_to():
        """Statements (in `land`, for a rooted arrival): `__landing_id` and `__landing_kind`, the id and kind the
        landing `dest_type` holds this arrival's root under: its own reservation when this root is the landing's
        origin's, else the loan of the landing on this root (`merge` made one per other root)."""
        destination = argument(builder, "dest_type")
        return [
            builder.let("__landing_root", origin_root(builder, inner_field(builder, "origin"))),
            builder.let("__landing_id", builder.record(entry("value", builder.int_of(0)))),
            builder.let("__landing_kind", builder.record(entry("value", borrow_field(builder, destination, "kind")))),
            builder.if_else(
                and_bool(
                    builder,
                    destination_holds(),
                    builder.equal(
                        builder.field(builder.use("__landing_root"), "id"),
                        builder.field(origin_root(builder, borrow_field(builder, destination, "origin")), "id"),
                    ),
                ),
                builder.module_builder.set(
                    builder.field(builder.use("__landing_id"), "value"),
                    builder.field(borrow_field(builder, destination, "held"), "value"),
                ),
                builder.foreach(
                    borrow_field(builder, destination, "loans"),
                    "__ll",
                    builder.if_only(
                        builder.equal(
                            builder.field(builder.use("__ll"), "root", "id"),
                            builder.field(builder.use("__landing_root"), "id"),
                        ),
                        builder.sequence(
                            builder.module_builder.set(
                                builder.field(builder.use("__landing_id"), "value"),
                                builder.field(builder.use("__ll"), "id"),
                            ),
                            builder.module_builder.set(
                                builder.field(builder.use("__landing_kind"), "value"),
                                builder.field(builder.use("__ll"), "kind"),
                            ),
                        ),
                    ),
                ),
            ),
        ]

    def land_statement(result_inner):
        """Statements of a conversion to `dest_type`: this reference's reservation ends (`release_to`), except at a
        block's landing (its join, `merge`; or another value's type naming a reservation), which holds what its type
        names until the landing value is consumed: a value holding that already keeps it (`same_held`); a rooted
        arrival's stake becomes the landing's borrow of its root (tracker `borrow_as`, checked in the arrival's own
        branch) under the id the landing holds that root by (`landing_to`: the landing's reservation for its origin's
        root, at the landing's kind; the landing's loan for another), and the arrival's own reservation ends; its loans
        are the landing's (`merge` unioned them: they go on as they are). An arrival holding nothing (no reservation,
        no loans: an unchecked or declared borrow) has nothing to join. A landing whose reference carries a level is
        not held (what it borrows lives in the caller): the arrival's reservation ends."""
        destination = argument(builder, "dest_type")
        return builder.if_only(
            builder.not_(same_held()),
            builder.if_else(
                and_bool(
                    builder,
                    builder.not_(is_output(builder, borrow_field(builder, destination, "level"))),
                    and_bool(
                        builder,
                        or_bool(builder, destination_holds(), destination_lends()),
                        or_bool(
                            builder,
                            rooted(),
                            builder.not_(
                                builder.equal(builder.field(inner_field(builder, "loans"), "len"), builder.int_of(0))
                            ),
                        ),
                    ),
                ),
                builder.sequence(
                    builder.if_only(
                        rooted(),
                        builder.sequence(
                            *landing_to(),
                            builder.let(
                                "__lad",
                                unwrap_method(
                                    builder,
                                    builder.call_method(
                                        tracker(builder),
                                        "borrow_as",
                                        builder.record(
                                            entry("xx", xx(builder)),
                                            entry("loc", loc(builder)),
                                            entry("root", builder.use("__landing_root")),
                                            entry("from", inner_field(builder, "held")),
                                            entry("to", builder.field(builder.use("__landing_id"), "value")),
                                            entry("path", inner_field(builder, "path")),
                                            entry("kind", builder.field(builder.use("__landing_kind"), "value")),
                                            entry("via", origin_via(builder, inner_field(builder, "origin"))),
                                            entry("how", builder.string("landing")),
                                        ),
                                    ),
                                    result_inner,
                                ),
                            ),
                        ),
                    ),
                    release(),
                ),
                release_to(destination),
            ),
        )

    def land():
        """Statement of a conversion to `dest_type` in a method yielding an eresult of a code value: `land_statement`,
        as the host function `host_borrow_land` (`_borrow_type_functions`); its errors leave the method."""
        return builder.let(
            "__landed",
            unwrap_method(
                builder,
                host_call_record(
                    builder,
                    "host_borrow_land",
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("inner", builder.use("inner")),
                    entry("dest_type", argument(builder, "dest_type")),
                ),
                code_value_type(builder),
            ),
        )

    def to_output(derived):
        """The type a cast to `dest_type` yields: the destination itself when it is a function's output (a
        function-level return's value, checked above: it carries the output typing, not a provenance) or a block's
        landing (`destination_names`, `destination_lends`: the value holds what the landing's type names, `land`, and
        nothing else: a derived reservation would go unnamed), else the derived borrow `derived`."""
        return builder.if_else(
            or_bool(
                builder,
                and_bool(
                    builder,
                    is_borrow_type(builder, argument(builder, "dest_type")),
                    is_output(builder, borrow_field(builder, argument(builder, "dest_type"), "level")),
                ),
                or_bool(builder, destination_names(), destination_lends()),
            ),
            argument(builder, "dest_type"),
            derived,
        )

    def to_plain(what):
        """Statements (in a method yielding an eresult of a code value): the reference becomes a plain value of its
        under (a cast to the under or to what it converts to; a dynamic operand, `consume_dynamic`): refused for a
        reference to an owned thing with a root (the plain value could outlive the borrow) and for an under that
        drops (the copy would drop it again: a field is used through the borrow, or the value moved out of its owner);
        else a shared use (`what`), then the reservation and the loans end."""
        return [
            builder.if_only(
                and_bool(
                    builder,
                    has_owned(builder, inner_field(builder, "owned")),
                    has_origin(builder, inner_field(builder, "origin")),
                ),
                return_method(
                    builder,
                    error_code_value(
                        builder,
                        loc(builder),
                        plain_refused(builder, builder.field(inner_field(builder, "owned"), "value"), under()),
                    ),
                ),
            ),
            builder.if_only(
                has_aspect_type(builder, xx(builder), under(), drop_aspect(builder)),
                return_method(
                    builder,
                    error_code_value(
                        builder,
                        loc(builder),
                        builder.concatenate(
                            builder.string("borrow: a reference to "),
                            type_description(builder, under()),
                            builder.string(
                                " (which drops) cannot become a plain copy of it: use its fields through the reference,"
                                " or move the value out of its owner"
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("__operand_use", use_(borrow_kind(builder, False), code_value_type(builder), what)),
            release_all(),
        ]

    def upcast_borrow(destination):
        """The borrow type `destination` (over a type this under converts to) with this reference's provenance."""
        return borrow_type(
            builder,
            borrow_field(builder, destination, "kind"),
            borrow_field(builder, destination, "under"),
            borrow_field(builder, destination, "owned"),
            builder.boolean(True),
            inner_field(builder, "origin"),
            inner_field(builder, "path"),
            derived_held(borrow_field(builder, destination, "kind")),
            loans=inner_field(builder, "loans"),
        )

    def is_borrow_type_over_convertible(destination):
        """Whether `destination` is a borrow type over a type this under converts to (an upcast of the referent)."""
        return and_bool(
            builder,
            builder.not_(is_borrow_type_of(builder, destination, under())),
            is_borrow_type_over_call(builder, under(), destination),
        )

    # The type of a block landing fed by borrows (`merge`, asked of the first arrival's type with the other
    # arrivals' types in order): a list every member of which is a borrow type over this under (an owned type's
    # reference or a plain one, as this one) is joined as a whole; any other list is the compiler's default rule's
    # (`type_merge_default`: another type's, or a mix). The join is a borrow of the lesser kind (shared when any
    # arrival is: a `mut` arriving at it is derived as `ref`, as any cast narrows a kind; a `ref` can never arrive at
    # a `mut` landing). When no arrival borrows anything (unchecked or declared borrows: no root, no loans) the
    # first arrival of that kind is the join itself (every arrival's cast to it, this one's included, holds nothing to
    # join: a reborrow holding no reservation). Otherwise the join takes the first rooted or lending arrival's
    # provenance (its origin, path and declared level) and, when that provenance is a root with no carried level, a
    # fresh reservation of the tracker in place of the arrival's own; its loans are the union of every arrival's
    # (an id once) and, unless the provenance carries a level, one loan per other root the rooted arrivals hold
    # (that arrival's path, the common prefix for two arrivals on one root; the join's kind; a fresh id). Every
    # arrival casts to it, and the cast (`land` above) registers, in the arrival's own branch, the landing's borrow
    # of the arrival's root under the id the join holds it by, so the landing value borrows every arrival's roots
    # until it is consumed, and nothing is registered for an arrival that borrowed nothing. A join over a provenance
    # that carries a level (what it borrows lives in the caller) is not held: every arrival's reservation ends at it.
    def _borrow_type_over_under(type_):
        return and_bool(
            builder,
            is_borrow_type(builder, type_),
            and_bool(
                builder,
                is_equal(builder, xx(builder), under(), borrow_field(builder, type_, "under")),
                builder.equal(
                    has_owned(builder, inner_field(builder, "owned")),
                    has_owned(builder, borrow_field(builder, type_, "owned")),
                ),
            ),
        )

    def _borrows_something(type_):
        return or_bool(
            builder,
            has_origin(builder, borrow_field(builder, type_, "origin")),
            builder.not_(builder.equal(builder.field(borrow_field(builder, type_, "loans"), "len"), builder.int_of(0))),
        )

    def _first_index(list_, variable_name, condition, label, index_name):
        """The index of the first element of `list_` (bound to `variable_name`) satisfying `condition`, -1 for none."""
        return builder.module_builder.labeled(
            label,
            builder.sequence(
                builder.let(index_name, builder.record(entry("value", builder.int_of(0)))),
                builder.foreach(
                    list_,
                    variable_name,
                    builder.sequence(
                        builder.if_only(
                            condition,
                            builder.module_builder.return_to(label, builder.field(builder.use(index_name), "value")),
                        ),
                        builder.increment(builder.field(builder.use(index_name), "value")),
                    ),
                ),
                builder.module_builder.return_to(label, builder.int_of(-1)),
            ),
        )

    def _merge():
        """The `merge` method body: the landing's type over this type (the first arrival's) and `others`."""
        return body(
            builder,
            builder.if_only(
                target_builder.any_of(
                    builder,
                    argument(builder, "others"),
                    "__arrival",
                    builder.not_(_borrow_type_over_under(builder.use("__arrival"))),
                    "__arrival_label",
                ),
                return_method(
                    builder,
                    builder.call(
                        builder.module_builder.eval_type_merge_default(),
                        builder.record(
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry("self", outer(builder)),
                            entry("others", argument(builder, "others")),
                        ),
                    ),
                ),
            ),
            builder.let("__arrivals", builder.list_new(eval_type(builder), outer(builder))),
            builder.foreach(
                argument(builder, "others"), "__other", builder.push(builder.use("__arrivals"), builder.use("__other"))
            ),
            builder.let(
                "__join_kind",
                builder.if_else(
                    target_builder.any_of(
                        builder,
                        builder.use("__arrivals"),
                        "__kind_arrival",
                        builder.not_(is_mutable(builder, borrow_field(builder, builder.use("__kind_arrival"), "kind"))),
                        "__kind_arrival_label",
                    ),
                    builder.module_builder.as_(borrow_kind(builder, False), builder.lower(borrow_kind_type(builder))),
                    builder.module_builder.as_(borrow_kind(builder, True), builder.lower(borrow_kind_type(builder))),
                ),
            ),
            builder.let(
                "__borrowing_index",
                _first_index(
                    builder.use("__arrivals"),
                    "__borrowing_arrival",
                    _borrows_something(builder.use("__borrowing_arrival")),
                    "__borrowing_label",
                    "__borrowing_position",
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("__borrowing_index"), builder.int_of(-1)),
                builder.sequence(
                    builder.let(
                        "__kind_index",
                        _first_index(
                            builder.use("__arrivals"),
                            "__kind_arrival_match",
                            kind_equal(
                                builder,
                                borrow_field(builder, builder.use("__kind_arrival_match"), "kind"),
                                builder.use("__join_kind"),
                            ),
                            "__kind_label",
                            "__kind_position",
                        ),
                    ),
                    return_method(
                        builder,
                        builder.eresult_ok(
                            eval_type(builder),
                            builder.call_method(builder.use("__arrivals"), "get", builder.use("__kind_index")),
                        ),
                    ),
                ),
            ),
            builder.let(
                "__join_type", builder.call_method(builder.use("__arrivals"), "get", builder.use("__borrowing_index"))
            ),
            # the join holds its origin's root: a root with no carried level
            builder.let(
                "__join_holds",
                and_bool(
                    builder,
                    has_origin(builder, borrow_field(builder, builder.use("__join_type"), "origin")),
                    builder.not_(
                        builder.field(
                            carried_level(
                                builder,
                                borrow_field(builder, builder.use("__join_type"), "origin"),
                                borrow_field(builder, builder.use("__join_type"), "level"),
                            ),
                            "is_some",
                        )
                    ),
                ),
            ),
            # the join takes the roots of the arrivals: unless its origin carries a level, every rooted arrival's
            # root other than its origin's is a loan of the join (one per root)
            builder.let(
                "__join_takes",
                builder.not_(
                    and_bool(
                        builder,
                        has_origin(builder, borrow_field(builder, builder.use("__join_type"), "origin")),
                        builder.field(
                            carried_level(
                                builder,
                                borrow_field(builder, builder.use("__join_type"), "origin"),
                                borrow_field(builder, builder.use("__join_type"), "level"),
                            ),
                            "is_some",
                        ),
                    )
                ),
            ),
            builder.let("__join_loans", builder.record(entry("loans", builder.list_new(loan_type(builder))))),
            builder.foreach(
                builder.use("__arrivals"),
                "__arrival",
                builder.sequence(
                    loans_add(
                        builder,
                        builder.field(builder.use("__join_loans"), "loans"),
                        borrow_field(builder, builder.use("__arrival"), "loans"),
                        "__arrival_loan",
                    ),
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.use("__join_takes"),
                            and_bool(
                                builder,
                                has_origin(builder, borrow_field(builder, builder.use("__arrival"), "origin")),
                                and_bool(
                                    builder,
                                    builder.field(borrow_field(builder, builder.use("__arrival"), "held"), "is_some"),
                                    builder.not_(
                                        and_bool(
                                            builder,
                                            has_origin(
                                                builder,
                                                borrow_field(builder, builder.use("__join_type"), "origin"),
                                            ),
                                            builder.equal(
                                                builder.field(
                                                    origin_root(
                                                        builder,
                                                        borrow_field(builder, builder.use("__arrival"), "origin"),
                                                    ),
                                                    "id",
                                                ),
                                                builder.field(
                                                    origin_root(
                                                        builder,
                                                        borrow_field(builder, builder.use("__join_type"), "origin"),
                                                    ),
                                                    "id",
                                                ),
                                            ),
                                        )
                                    ),
                                ),
                            ),
                        ),
                        builder.sequence(
                            builder.let(
                                "__arrival_root",
                                origin_root(builder, borrow_field(builder, builder.use("__arrival"), "origin")),
                            ),
                            builder.let("__new_loans", builder.list_new(loan_type(builder))),
                            builder.let(
                                "__seen",
                                builder.record(
                                    entry(
                                        "value", builder.module_builder.as_(builder.boolean(False), bool_type(builder))
                                    )
                                ),
                            ),
                            builder.foreach(
                                builder.field(builder.use("__join_loans"), "loans"),
                                "__loan",
                                builder.if_else(
                                    builder.equal(
                                        builder.field(builder.use("__loan"), "root", "id"),
                                        builder.field(builder.use("__arrival_root"), "id"),
                                    ),
                                    builder.sequence(
                                        builder.module_builder.set(
                                            builder.field(builder.use("__seen"), "value"), builder.boolean(True)
                                        ),
                                        builder.push(
                                            builder.use("__new_loans"),
                                            builder.record(
                                                entry("root", builder.field(builder.use("__loan"), "root")),
                                                entry(
                                                    "path",
                                                    host_call_record(
                                                        builder,
                                                        "host_common_path",
                                                        entry(
                                                            "first_path", builder.field(builder.use("__loan"), "path")
                                                        ),
                                                        entry(
                                                            "second_path",
                                                            borrow_field(builder, builder.use("__arrival"), "path"),
                                                        ),
                                                    ),
                                                ),
                                                entry("kind", builder.field(builder.use("__loan"), "kind")),
                                                entry("id", builder.field(builder.use("__loan"), "id")),
                                                entry("via", builder.field(builder.use("__loan"), "via")),
                                            ),
                                        ),
                                    ),
                                    builder.push(builder.use("__new_loans"), builder.use("__loan")),
                                ),
                            ),
                            builder.if_only(
                                builder.not_(builder.field(builder.use("__seen"), "value")),
                                builder.push(
                                    builder.use("__new_loans"),
                                    builder.record(
                                        entry("root", builder.use("__arrival_root")),
                                        entry("path", borrow_field(builder, builder.use("__arrival"), "path")),
                                        entry("kind", builder.use("__join_kind")),
                                        entry("id", builder.call_method(tracker(builder), "next_id", builder.tuple())),
                                        entry(
                                            "via",
                                            origin_via(
                                                builder, borrow_field(builder, builder.use("__arrival"), "origin")
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            builder.module_builder.set(
                                builder.field(builder.use("__join_loans"), "loans"), builder.use("__new_loans")
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.eresult_ok(
                    eval_type(builder),
                    borrow_type(
                        builder,
                        builder.use("__join_kind"),
                        under(),
                        inner_field(builder, "owned"),
                        borrow_field(builder, builder.use("__join_type"), "declared"),
                        borrow_field(builder, builder.use("__join_type"), "origin"),
                        borrow_field(builder, builder.use("__join_type"), "path"),
                        builder.if_else(
                            builder.use("__join_holds"),
                            builder.option_some(
                                int_type(builder), builder.call_method(tracker(builder), "next_id", builder.tuple())
                            ),
                            borrow_field(builder, builder.use("__join_type"), "held"),
                        ),
                        level=borrow_field(builder, builder.use("__join_type"), "level"),
                        loans=builder.field(builder.use("__join_loans"), "loans"),
                        payload=borrow_field(builder, builder.use("__join_type"), "payload"),
                    ),
                )
            ),
        )

    self_type(
        builder,
        out,
        "borrow_type",
        builder.concatenate(
            builder.if_else(
                is_mutable(builder, inner_field(builder, "kind")),
                builder.string_constant("mut "),
                builder.string_constant("ref "),
            ),
            type_description(builder, under()),
        ),
        builder.module_builder.if_of(
            [
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "field")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "set")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "bind")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "initial_bind")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), drop_aspect_id(builder)),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), lower_use(builder, "borrow_type_interface_id")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(
                        argument(builder, "key"), builder.lower(builder.field(builder.use("values"), "loans_aspect_id"))
                    ),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(
                        argument(builder, "key"), builder.lower(builder.field(builder.use("values"), "under_aspect_id"))
                    ),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                # the thread aspects are the borrow's own (below), whatever it is a borrow of
                *[
                    (
                        builder.equal(argument(builder, "key"), thread_aspect_id),
                        builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                    )
                    for thread_aspect_id in target_builder.thread_ids(builder)
                ],
                # a reference carries its under's view (host_wrap applies it where the reference is made) and has none
                # of its own: a composite's bind/initial_bind seeing no view binds the borrowed value whole
                (
                    builder.equal(
                        argument(builder, "key"), builder.lower(builder.field(builder.use("values"), "view_aspect_id"))
                    ),
                    builder.option_none(builder.module_builder.types_aspect()),
                ),
                # a dynamic operand (a register of the dynamic target): the kept reference, as its reference type
                # becomes one
                (
                    and_bool(
                        builder,
                        builder.equal(
                            argument(builder, "key"), builder.module_builder.eval_aspect_consume_dynamic_id()
                        ),
                        and_bool(
                            builder,
                            has_reference(builder, under()),
                            has_aspect_type(
                                builder,
                                xx(builder),
                                ref_type(builder, under(), inner_field(builder, "kind")),
                                aspect_interface(builder, "consume_dynamic"),
                            ),
                        ),
                    ),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                # a reference with a root is a borrow of a binding of the function it is in (an owner, a local, a
                # borrow parameter): it refuses to leave it (values.atz's `leaves_aspect`, below), whatever its type
                # names; one carrying a level leaves through the output's cast, which checks it
                (
                    and_bool(
                        builder,
                        builder.equal(
                            argument(builder, "key"),
                            builder.lower(builder.field(builder.use("values"), "leaves_aspect_id")),
                        ),
                        and_bool(
                            builder,
                            has_origin(builder, inner_field(builder, "origin")),
                            builder.not_(
                                builder.field(
                                    carried_level(
                                        builder, inner_field(builder, "origin"), inner_field(builder, "level")
                                    ),
                                    "is_some",
                                )
                            ),
                        ),
                    ),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                # a reference to an owned thing with a root reads as its plain under only at a host boundary
                (
                    and_bool(
                        builder,
                        builder.equal(
                            argument(builder, "key"),
                            builder.lower(builder.field(builder.use("values"), "plain_aspect_id")),
                        ),
                        and_bool(
                            builder,
                            has_origin(builder, inner_field(builder, "origin")),
                            has_owned(builder, inner_field(builder, "owned")),
                        ),
                    ),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                # a reference with a root refuses to be kept past a call (values.atz's `escape_aspect`, below) and is
                # held for a call it is an argument of (`argument_aspect`)
                *[
                    (
                        and_bool(
                            builder,
                            builder.equal(
                                argument(builder, "key"), builder.lower(builder.field(builder.use("values"), id_name))
                            ),
                            has_origin(builder, inner_field(builder, "origin")),
                        ),
                        builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                    )
                    for id_name in ["escape_aspect_id", "argument_aspect_id"]
                ],
                # and is held while it leaves a block for its landing (`carry_aspect`); one carrying a level (reached
                # from a lifetime function's borrowed parameter: what it borrows lives in the caller) leaves as
                # `leaves_aspect` lets it, through the output's cast
                (
                    and_bool(
                        builder,
                        builder.equal(
                            argument(builder, "key"),
                            builder.lower(builder.field(builder.use("values"), "carry_aspect_id")),
                        ),
                        and_bool(
                            builder,
                            has_origin(builder, inner_field(builder, "origin")),
                            builder.not_(
                                builder.field(
                                    carried_level(
                                        builder, inner_field(builder, "origin"), inner_field(builder, "level")
                                    ),
                                    "is_some",
                                )
                            ),
                        ),
                    ),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                # hashing and equality are the under's over the place (`hash_aspect`, `equal_aspect` below)
                *[
                    (
                        and_bool(
                            builder,
                            builder.equal(
                                argument(builder, "key"), builder.lower(builder.field(builder.use("values"), id_name))
                            ),
                            has_aspect_type(
                                builder,
                                xx(builder),
                                under(),
                                builder.lower(builder.field(builder.use("values"), interface_name)),
                            ),
                        ),
                        builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                    )
                    for id_name, interface_name in [
                        ("hash_aspect_id", "hash_aspect"),
                        ("equal_aspect_id", "equal_aspect"),
                    ]
                ],
                borrow_union_dispatch(
                    builder,
                    under(),
                    inner_field(builder, "kind"),
                    inner_field(builder, "origin"),
                    inner_field(builder, "path"),
                    inner_field(builder, "held"),
                    inner_field(builder, "loans"),
                    owned=inner_field(builder, "owned"),
                    through=True,
                ),
            ],
            # An operator is the under's, which takes its operands by casting them to its type (a borrow reads as
            # its place); what the borrow is to the target (its storage, size, alignment, zero) is the pointer
            # reference type's (the reference aspect's `ref_type`); nothing else.
            builder.if_else(
                is_operator_key(builder, argument(builder, "key")),
                type_aspect(builder, xx(builder), under(), argument(builder, "key")),
                builder.if_else(
                    has_reference(builder, under()),
                    type_aspect(
                        builder,
                        xx(builder),
                        ref_type(builder, under(), inner_field(builder, "kind")),
                        argument(builder, "key"),
                    ),
                    builder.option_none(builder.module_builder.types_aspect()),
                ),
            ),
        ),
        # A borrow type is made by a cast from a reference (which does the conversion), is itself, or is made from a
        # value of its under type that is a dropping composite (a record with owned parts: the payload of a union read
        # in place) as its view (values.atz's `view_aspect`: the parts read as owner-typed values, nothing moved, so no
        # later materialization moves a part out of its owner; `host_wrap` gives the reference its provenance where it
        # is derived), or an element view of it (the element's place, elem_view.atz). A plain value (one that does not
        # drop: a plain local, parameter, field or temporary) never converts: borrows come only from owned values (make
        # the value owned first: destructor.local), and a raw pointer or host handle re-enters as a borrow only through
        # the sys layers' `unchecked_borrow`.
        body(
            builder,
            # an output (a `lifetimes.func` result) is made only from a reference (its cast checks the level)
            builder.if_only(
                is_output(builder, inner_field(builder, "level")),
                return_method(builder, same_borrow_type(argument(builder, "source_type"))),
            ),
            builder.return_(
                or_bool(
                    builder,
                    or_bool(
                        builder,
                        same_borrow_type(argument(builder, "source_type")),
                        and_bool(
                            builder,
                            is_equal(builder, xx(builder), under(), argument(builder, "source_type")),
                            and_bool(
                                builder,
                                has_aspect_type(
                                    builder, xx(builder), argument(builder, "source_type"), drop_aspect(builder)
                                ),
                                builder.field(
                                    aspect_lookup(
                                        builder,
                                        xx(builder),
                                        argument(builder, "source_type"),
                                        builder.lower(builder.field(builder.use("values"), "view_aspect")),
                                    ),
                                    "is_some",
                                ),
                            ),
                        ),
                    ),
                    is_view_of(builder, argument(builder, "source_type"), under()),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                ok_code_value(
                    builder,
                    reference_make_in_method(
                        builder,
                        under(),
                        argument(builder, "cv"),
                        inner_field(builder, "kind"),
                        outer(builder),
                        code_value_type(builder),
                    ),
                )
            ),
        ),
        # A reference casts to a borrow type whose kind it allows over the same under (a reborrow) or over a type the
        # under converts to (an upcast, the provenance kept) and, unless it is a borrow of an owned thing with a root
        # (the plain value could outlive the borrow), to the under type itself (a shared use) and to whatever the
        # under type converts to (its cast to the destination, else the destination's cast from it: a target's slot
        # type takes the value by storing it).
        or_bool(
            builder,
            and_bool(
                builder,
                or_bool(
                    builder,
                    is_borrow_type_of(builder, argument(builder, "dest_type"), under()),
                    is_borrow_type_over_convertible(argument(builder, "dest_type")),
                ),
                or_bool(
                    builder,
                    is_output(builder, borrow_field(builder, argument(builder, "dest_type"), "level")),
                    builder.not_(
                        kind_above(
                            builder,
                            borrow_field(builder, argument(builder, "dest_type"), "kind"),
                            inner_field(builder, "kind"),
                        )
                    ),
                ),
            ),
            or_bool(
                builder,
                is_equal(builder, xx(builder), under(), argument(builder, "dest_type")),
                type_can_convert(builder, xx(builder), loc(builder), under(), argument(builder, "dest_type")),
            ),
        ),
        body(
            builder,
            # A reference already typed as a function's output (a function-level return's value, checked when it was
            # made) converts to that output type as it is.
            builder.if_only(
                and_bool(
                    builder,
                    is_output(builder, inner_field(builder, "level")),
                    and_bool(
                        builder,
                        same_borrow_type(argument(builder, "dest_type")),
                        and_bool(
                            builder,
                            is_output(builder, borrow_field(builder, argument(builder, "dest_type"), "level")),
                            builder.equal(
                                builder.field(inner_field(builder, "level"), "value", "level"),
                                builder.field(
                                    borrow_field(builder, argument(builder, "dest_type"), "level"),
                                    "value",
                                    "level",
                                ),
                            ),
                        ),
                    ),
                ),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            # To a function's output (`lifetimes.output`): the reference must carry a level at or before the output's
            # (reached from a borrowed parameter, or a call's result over such); a local's borrow carries none.
            builder.if_only(
                and_bool(
                    builder,
                    is_borrow_type(builder, argument(builder, "dest_type")),
                    is_output(builder, borrow_field(builder, argument(builder, "dest_type"), "level")),
                ),
                builder.if_only(
                    builder.not_(
                        level_within(
                            builder,
                            carried_level(builder, inner_field(builder, "origin"), inner_field(builder, "level")),
                            builder.field(borrow_field(builder, argument(builder, "dest_type"), "level"), "value"),
                        )
                    ),
                    return_method(
                        builder,
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("borrow: a function's result ("),
                                type_description(builder, argument(builder, "dest_type")),
                                builder.string(") borrows only from its borrowed parameters; this reference to "),
                                type_description(builder, under()),
                                builder.string(" is not reached from one"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                and_bool(
                    builder,
                    is_borrow_type(builder, argument(builder, "dest_type")),
                    and_bool(
                        builder,
                        is_output(builder, borrow_field(builder, argument(builder, "dest_type"), "level")),
                        kind_above(
                            builder,
                            borrow_field(builder, argument(builder, "dest_type"), "kind"),
                            inner_field(builder, "kind"),
                        ),
                    ),
                ),
                return_method(
                    builder,
                    error_code_value(
                        builder,
                        loc(builder),
                        builder.concatenate(
                            builder.string("borrow: a function's result ("),
                            type_description(builder, argument(builder, "dest_type")),
                            builder.string(") is a mutable borrow, but this reference to "),
                            type_description(builder, under()),
                            builder.string(" is shared: a shared parameter cannot give a mutable result"),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                is_borrow_type_of(builder, argument(builder, "dest_type"), under()),
                builder.sequence(
                    builder.let("borrow_kind", borrow_field(builder, argument(builder, "dest_type"), "kind")),
                    builder.if_only(
                        kind_above(builder, builder.use("borrow_kind"), inner_field(builder, "kind")),
                        return_method(
                            builder,
                            error_code_value(
                                builder,
                                loc(builder),
                                "a shared reference cannot be borrowed mutably",
                            ),
                        ),
                    ),
                    builder.let("__use", use_(builder.use("borrow_kind"), code_value_type(builder), "borrow cast")),
                    land(),
                    return_method(
                        builder,
                        ok_code_value(
                            builder,
                            retag_in_method(
                                builder,
                                argument(builder, "cv"),
                                to_output(reborrow(builder.use("borrow_kind"), builder.boolean(True))),
                                code_value_type(builder),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                is_borrow_type_over_convertible(argument(builder, "dest_type")),
                builder.sequence(
                    builder.let("borrow_kind", borrow_field(builder, argument(builder, "dest_type"), "kind")),
                    builder.if_only(
                        kind_above(builder, builder.use("borrow_kind"), inner_field(builder, "kind")),
                        return_method(
                            builder,
                            error_code_value(
                                builder,
                                loc(builder),
                                "a shared reference cannot be borrowed mutably",
                            ),
                        ),
                    ),
                    builder.let("__use", use_(builder.use("borrow_kind"), code_value_type(builder), "borrow upcast")),
                    land(),
                    # an element view's place is the viewed type's, an owner's under is what it reads as (the
                    # same place: the pointer as it is); another under converts, the converted value's place
                    # borrowed
                    builder.let(
                        "under_converted",
                        builder.if_else(
                            or_bool(
                                builder,
                                is_view_of(
                                    builder,
                                    under(),
                                    borrow_field(builder, argument(builder, "dest_type"), "under"),
                                ),
                                is_owner_over(
                                    builder,
                                    under(),
                                    borrow_field(builder, argument(builder, "dest_type"), "under"),
                                ),
                            ),
                            argument(builder, "cv"),
                            unwrap_code_value_method(
                                builder,
                                reference_make_call(
                                    builder,
                                    borrow_field(builder, argument(builder, "dest_type"), "under"),
                                    unwrap_code_value_method(
                                        builder,
                                        cast_value(
                                            builder,
                                            xx(builder),
                                            loc(builder),
                                            borrow_field(builder, argument(builder, "dest_type"), "under"),
                                            reference_read_in_method(
                                                builder,
                                                under(),
                                                argument(builder, "cv"),
                                                inner_field(builder, "kind"),
                                                code_value_type(builder),
                                            ),
                                        ),
                                    ),
                                    builder.use("borrow_kind"),
                                ),
                            ),
                        ),
                    ),
                    # the converted reference is kept by whatever the cast is for (a declared binding, a parameter,
                    # a result, a composite's part, a landing): the target keeps it (`materialize`)
                    return_method(
                        builder,
                        ok_code_value(
                            builder,
                            reference_materialize_in_method(
                                builder,
                                borrow_field(builder, argument(builder, "dest_type"), "under"),
                                builder.use("under_converted"),
                                builder.use("borrow_kind"),
                                to_output(upcast_borrow(argument(builder, "dest_type"))),
                                code_value_type(builder),
                            ),
                        ),
                    ),
                ),
            ),
            *to_plain("borrow to under"),
            builder.let(
                "under_value",
                reference_read_in_method(
                    builder, under(), argument(builder, "cv"), inner_field(builder, "kind"), code_value_type(builder)
                ),
            ),
            builder.if_only(
                is_equal(builder, xx(builder), under(), argument(builder, "dest_type")),
                return_method(builder, ok_code_value(builder, builder.use("under_value"))),
            ),
            builder.return_(
                cast_value(
                    builder, xx(builder), loc(builder), argument(builder, "dest_type"), builder.use("under_value")
                )
            ),
        ),
        same_borrow_type(argument(builder, "other")),
        merge=_merge(),
    )
    out.append(
        builder.implement_interface(
            builder.use("borrow_type"),
            builder.field(builder.use("values"), "leaves_aspect"),
            entry(
                "leaves",
                builder.eresult_error(
                    builder.tuple(),
                    argument(builder, "loc"),
                    builder.concatenate(
                        builder.string("function returns a borrow ("),
                        type_description(builder, outer(builder)),
                        builder.string(
                            ") of one of its own bindings, which drop as it returns: return an owned value (move() it"
                        ),
                        builder.string(
                            " out), or make it a lifetime function whose output borrows from a borrowed parameter"
                        ),
                    ),
                ),
            ),
        )
    )
    # Kept past the call it is passed to (a coroutine frame by value, which can be spawned or stored): nothing
    # bounds how long its root would stay borrowed. Awaiting the coroutine in place lends it for the await instead.
    out.append(
        builder.implement_interface(
            builder.use("borrow_type"),
            builder.field(builder.use("values"), "escape_aspect"),
            entry("escape", escape_refused(builder, outer(builder))),
        )
    )

    # The thread aspects (values.atz): a borrow refers to a binding of the function (its root, or the loans of the
    # value it was reached through), so it never detaches; a mutable borrow moves to another thread when its under
    # does (the thread then has the only access), a shared one when the under may be shared, and either is shared
    # between threads when the under is.
    # (what the borrow refers to: the owned type when it borrows an owned thing, else its under)
    def thread_check(name):
        return builder.call(
            builder.lower(builder.field(builder.use("values"), name + "_check")),
            record_xx_loc(
                builder,
                entry(
                    "type",
                    builder.if_else(
                        has_owned(builder, inner_field(builder, "owned")),
                        builder.field(inner_field(builder, "owned"), "value"),
                        under(),
                    ),
                ),
            ),
        )

    out.append(
        builder.implement_interface(
            builder.use("borrow_type"),
            builder.field(builder.use("values"), "detach_interface"),
            entry(
                "detach",
                target_builder.thread_no(
                    builder,
                    outer(builder),
                    builder.string("a borrow refers to a binding of the function: it may not outlive the function"),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("borrow_type"),
            builder.field(builder.use("values"), "send_interface"),
            entry(
                "send",
                builder.if_else(
                    is_mutable(builder, inner_field(builder, "kind")), thread_check("send"), thread_check("sync")
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("borrow_type"),
            builder.field(builder.use("values"), "sync_interface"),
            entry("sync", thread_check("sync")),
        )
    )
    # A block's result leaving the block (values.atz's `carry_aspect`): its reservation becomes a borrow of its place at
    # its kind (`promote_in_method`, checked), registered before the block's bindings drop and held by the carried value
    # under the id its type already names (an `if`/`match` arm is converted to the landing's join first, so it holds
    # the join's reservation here: promoting in place keeps the type and the tracker in step; a labeled block's
    # return site is carried as its own type, and its cast to the join after the exit's cleanups moves the borrow
    # under the join's), so a root the block drops refuses to drop while the result borrows it; the landing value
    # goes on holding it (the cast's `land`) until it is consumed.
    out.append(
        builder.implement_interface(
            builder.use("borrow_type"),
            builder.field(builder.use("values"), "carry_aspect"),
            entry(
                "carry",
                body(
                    builder,
                    builder.let(
                        "id",
                        promote_in_method(
                            builder,
                            inner_field(builder, "origin"),
                            inner_field(builder, "held"),
                            inner_field(builder, "path"),
                            inner_field(builder, "kind"),
                            "carried",
                            code_value_type(builder),
                        ),
                    ),
                    # the carried reference is kept past the block: the target keeps it (`materialize`)
                    builder.return_(
                        ok_code_value(
                            builder,
                            reference_materialize_in_method(
                                builder,
                                under(),
                                argument(builder, "cv"),
                                inner_field(builder, "kind"),
                                borrow_type(
                                    builder,
                                    inner_field(builder, "kind"),
                                    under(),
                                    inner_field(builder, "owned"),
                                    inner_field(builder, "declared"),
                                    inner_field(builder, "origin"),
                                    inner_field(builder, "path"),
                                    builder.option_some(int_type(builder), builder.use("id")),
                                    level=inner_field(builder, "level"),
                                    loans=inner_field(builder, "loans"),
                                ),
                                code_value_type(builder),
                            ),
                        )
                    ),
                ),
            ),
        )
    )

    # An argument of a call: its reservation (an owned binding's reference converted to the parameter reserves it)
    # becomes a borrow of its place at its kind for the call (`promote_in_method`: checked against the live borrows, the
    # call's earlier arguments' among them, and against the receivers awaiting their mutable borrow at the call,
    # tracker `activation_check`: `x.m(x as ref)` with a `mut` self is refused), ended once the call has all its
    # arguments.
    out.append(
        builder.implement_interface(
            builder.use("borrow_type"),
            builder.field(builder.use("values"), "argument_aspect"),
            entry(
                "argument_hold",
                body(
                    builder,
                    builder.let(
                        "id",
                        promote_in_method(
                            builder,
                            inner_field(builder, "origin"),
                            inner_field(builder, "held"),
                            inner_field(builder, "path"),
                            inner_field(builder, "kind"),
                            "argument",
                            builder.module_builder.types_int_box(),
                        ),
                    ),
                    builder.let(
                        "__argument_hold",
                        unwrap_method(
                            builder,
                            builder.call_method(
                                tracker(builder),
                                "activation_check",
                                builder.record(
                                    entry("loc", loc(builder)),
                                    entry(
                                        "root",
                                        builder.field(origin_root(builder, inner_field(builder, "origin")), "id"),
                                    ),
                                    entry("path", inner_field(builder, "path")),
                                    entry("id", builder.use("id")),
                                ),
                            ),
                            builder.module_builder.types_int_box(),
                        ),
                    ),
                    builder.return_(builder.eresult_ok(builder.module_builder.types_int_box(), builder.use("id"))),
                ),
            ),
            entry(
                "argument_release",
                body(
                    builder,
                    _unreserve(
                        builder,
                        inner_field(builder, "origin"),
                        builder.option_some(int_type(builder), argument(builder, "id")),
                    ),
                    builder.return_(builder.int_of(0)),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("borrow_type"),
            builder.field(builder.use("values"), "plain_aspect"),
            entry(
                "plain",
                body(
                    builder,
                    builder.let("__use", use_(borrow_kind(builder, False), code_value_type(builder), "borrow plain")),
                    release_all(),
                    builder.return_(
                        reference_read_eresult(builder, under(), argument(builder, "cv"), inner_field(builder, "kind"))
                    ),
                ),
            ),
        )
    )

    # what the borrow reads as where nothing fixes a type for it (values.atz's `under_aspect`): its cast to it reads the
    # place
    out.append(
        builder.implement_interface(
            builder.use("borrow_type"), builder.field(builder.use("values"), "under_aspect"), entry("under", under())
        )
    )

    for interface_name, method, arguments in [
        ("hash_aspect", "hash", ["cv"]),
        ("equal_aspect", "equal", ["left", "right"]),
    ]:
        interface = builder.lower(builder.field(builder.use("values"), interface_name))
        out.append(
            builder.implement_interface(
                builder.use("borrow_type"),
                builder.field(builder.use("values"), interface_name),
                entry(
                    method,
                    body(
                        builder,
                        builder.let(
                            "__use", use_(borrow_kind(builder, False), code_value_type(builder), "borrow " + method)
                        ),
                        builder.return_(
                            interface_call(
                                builder,
                                interface,
                                method,
                                aspect_of_type(builder, xx(builder), under(), interface),
                                record_xx_loc(
                                    builder,
                                    entry(
                                        arguments[0],
                                        reference_read_in_method(
                                            builder,
                                            under(),
                                            argument(builder, arguments[0]),
                                            inner_field(builder, "kind"),
                                            code_value_type(builder),
                                        ),
                                    ),
                                    *[entry(name, argument(builder, name)) for name in arguments[1:]],
                                ),
                            )
                        ),
                    ),
                ),
            )
        )

    def wrap_part(result_value):
        return wrap_in_method(
            builder,
            result_value,
            inner_field(builder, "kind"),
            inner_field(builder, "origin"),
            inner_field(builder, "path"),
            argument(builder, "key"),
            inner_field(builder, "held"),
            inner_field(builder, "loans"),
            code_value_type(builder),
        )

    # `.raw()` on a reference to an owned thing; a part of a composite under (the record aspect's `take_fields`: the
    # part read in place, the other parts left to the owner; the under's own field access treats a value it reads as
    # a temporary, whose parts not read drop); the under type's fields otherwise (methods).
    record_interface = aspect_interface(builder, "record")
    delegate_field(
        builder,
        out,
        "borrow_type",
        under,
        "the value has no fields",
        wrap=wrap_part,
        read=lambda code_value: reference_read_in_method(
            builder, under(), code_value, inner_field(builder, "kind"), code_value_type(builder)
        ),
        prelude=[
            builder.if_only(
                and_bool(
                    builder,
                    has_owned(builder, inner_field(builder, "owned")),
                    is_raw_key(builder, argument(builder, "key")),
                ),
                # the raw pointer is unchecked: the loans end with the reference it is read from
                builder.sequence(
                    loans_release(builder, inner_field(builder, "loans")),
                    return_method(
                        builder,
                        ok_code_value(
                            builder,
                            raw_method(
                                builder,
                                under(),
                                reference_read_in_method(
                                    builder,
                                    under(),
                                    argument(builder, "value"),
                                    inner_field(builder, "kind"),
                                    code_value_type(builder),
                                ),
                                inner_field(builder, "origin"),
                                inner_field(builder, "path"),
                                inner_field(builder, "held"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("under_record", aspect_lookup(builder, xx(builder), under(), record_interface)),
            builder.if_only(
                and_bool(
                    builder,
                    builder.field(builder.use("under_record"), "is_some"),
                    builder.call_method(
                        interface_call_no_argument(
                            builder,
                            record_interface,
                            "field_types",
                            builder.field(builder.use("under_record"), "value"),
                        ),
                        "has",
                        argument(builder, "key"),
                    ),
                ),
                builder.sequence(
                    builder.let(
                        "under_place",
                        reference_read_in_method(
                            builder,
                            under(),
                            argument(builder, "value"),
                            inner_field(builder, "kind"),
                            code_value_type(builder),
                        ),
                    ),
                    builder.let(
                        "under_part_result",
                        unwrap_method(
                            builder,
                            builder.call_method(
                                interface_call(
                                    builder,
                                    record_interface,
                                    "take_fields",
                                    builder.field(builder.use("under_record"), "value"),
                                    record_xx_loc(
                                        builder, entry("value", code_value_value(builder, builder.use("under_place")))
                                    ),
                                ),
                                "get",
                                argument(builder, "key"),
                            ),
                            code_value_type(builder),
                        ),
                    ),
                    builder.let(
                        "under_part_code",
                        unwrap_method(
                            builder,
                            code_sequence(
                                builder,
                                code_value_code(builder, builder.use("under_place")),
                                code_value_code(builder, builder.use("under_part_result")),
                            ),
                            code_value_type(builder),
                        ),
                    ),
                    return_method(
                        builder,
                        ok_code_value(
                            builder,
                            wrap_part(
                                code_value_of(
                                    builder,
                                    builder.use("under_part_code"),
                                    code_value_value(builder, builder.use("under_part_result")),
                                )
                            ),
                        ),
                    ),
                ),
            ),
        ],
    )

    # Assigning through a reference: the place's value replaced, then the target's mutable use. A place whose type
    # drops (the owner type's when the under has one: destructor.atz's owned values, a dropping union; a composite
    # whose components drop) holds a value: it is taken out and dropped and the new one put in (`replace_in_place`);
    # any other place is replaced through the reference (the aspect's `write`). Each converts the value (consuming a
    # reservation it holds: `c.at(i) = c.at(j)`, the read element's shared reservation) before the mutable use of the
    # target is checked (`assigned`), as the write follows the read.
    def assigned(result_value):
        """Leaves the `set` method with the assignment's result `result_value` after the target's mutable use and
        release."""
        return builder.sequence(
            builder.let("__set_result", result_value),
            builder.let("__use", use_(borrow_kind(builder, True), code_value_type(builder), "borrow set")),
            release_all(),
            return_method(builder, builder.use("__set_result")),
        )

    out.append(
        builder.implement_interface(
            builder.use("borrow_type"),
            builder.module_builder.eval_aspect_set(),
            entry(
                "set",
                body(
                    builder,
                    builder.if_only(
                        builder.not_(is_mutable(builder, inner_field(builder, "kind"))),
                        return_method(
                            builder,
                            error_code_value(builder, loc(builder), "assignment through a shared reference"),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(code_value_has_value(builder, argument(builder, "value"))),
                        return_method(
                            builder, error_code_value(builder, loc(builder), "assigned expression has no value")
                        ),
                    ),
                    # a dropping place is replaced in the place itself (the old value taken out of it, the new one
                    # put in): the place read through the reference must still be one the target reaches (the
                    # aspect's `is_place`, what its `write` refuses on: a kept reference of the value model is a copy)
                    builder.if_only(
                        and_bool(
                            builder,
                            or_bool(
                                builder,
                                has_owned(builder, inner_field(builder, "owned")),
                                has_aspect_type(builder, xx(builder), under(), drop_aspect(builder)),
                            ),
                            builder.not_(
                                reference_is_place(
                                    builder,
                                    under(),
                                    reference_read_in_method(
                                        builder,
                                        under(),
                                        argument(builder, "target"),
                                        inner_field(builder, "kind"),
                                        code_value_type(builder),
                                    ),
                                )
                            ),
                        ),
                        return_method(
                            builder,
                            error_code_value(
                                builder,
                                loc(builder),
                                builder.concatenate(
                                    builder.string("borrow: a "),
                                    type_description(builder, under()),
                                    builder.string(
                                        " place cannot be replaced through a kept reference on this target: the"
                                    ),
                                    builder.string(
                                        " old value is taken out of the place and the new one put in it, and the"
                                    ),
                                    builder.string(" reference no longer reaches the place"),
                                ),
                            ),
                        ),
                    ),
                    # a dropping place (the owner's when the under has one, read as the owner type) is replaced in
                    # the place itself
                    builder.if_only(
                        or_bool(
                            builder,
                            has_owned(builder, inner_field(builder, "owned")),
                            has_aspect_type(builder, xx(builder), under(), drop_aspect(builder)),
                        ),
                        builder.sequence(
                            builder.let(
                                "__replaced_read",
                                reference_read_in_method(
                                    builder,
                                    under(),
                                    argument(builder, "target"),
                                    inner_field(builder, "kind"),
                                    code_value_type(builder),
                                ),
                            ),
                            builder.let(
                                "__replaced_place",
                                builder.if_else(
                                    has_owned(builder, inner_field(builder, "owned")),
                                    retag_in_method(
                                        builder,
                                        builder.use("__replaced_read"),
                                        builder.field(inner_field(builder, "owned"), "value"),
                                        code_value_type(builder),
                                    ),
                                    builder.use("__replaced_read"),
                                ),
                            ),
                            *target_builder.replace_in_place(
                                builder, builder.use("__replaced_place"), argument(builder, "value"), assigned
                            ),
                        ),
                    ),
                    # any other place is replaced through the reference (the aspect's `write`: the target's store,
                    # refused where it cannot reach the place through a kept reference)
                    assigned(
                        builder.match_eresult(
                            reference_write_eresult(
                                builder,
                                under(),
                                argument(builder, "target"),
                                inner_field(builder, "kind"),
                                argument(builder, "value"),
                            ),
                            "__write_code",
                            ok_code_value(builder, code_value_no_value(builder, builder.use("__write_code"))),
                            builder.eresult_errors(code_value_type(builder), builder.use("__write_code")),
                        )
                    ),
                ),
            ),
        )
    )

    def borrow_binding(inner, id_, binding_loans=None, alias=None):
        return construct(
            builder,
            "borrow_binding",
            entry("inner", inner),
            entry("borrow_type", outer(builder)),
            entry("state", builder.call_method(tracker(builder), "state_new", builder.tuple())),
            entry("id", id_),
            entry(
                "binding_loans", binding_loans if binding_loans is not None else builder.list_new(loan_type(builder))
            ),
            entry("alias", alias if alias is not None else builder.boolean(False)),
        )

    # Binding: a declared borrow type, or a derived reference to an owned thing (at the kind it allows: cast it to
    # its ref type to hold less), binds as a tracked borrow (registered with its root when it has one; a root itself
    # for what is derived from it): the pointer is bound (the pointer type's binding: the borrow moves). A derived
    # plain reference binds a copy of the place's value, unless its under drops or the reference is itself stored (a
    # composite's part bound at its place in the composite's slot, as the composite's type holds it). One question
    # decides it, the one Rust's Copy answers: a type that drops (values.atz's `drop_aspect`: an owner, or a composite
    # with owned parts) is a place, never copied; a borrow of it is bound as the borrow it is. Reads through the binding
    # derive from the borrow (`host_wrap`). A type that does not drop is a value: a derived reference to one is a copy,
    # read once where it is bound.
    def no_reference(result_type, what):
        return builder.if_only(
            builder.not_(has_reference(builder, under())),
            return_method(
                builder,
                builder.eresult_error(
                    result_type,
                    loc(builder),
                    builder.concatenate(
                        builder.string("borrow: "),
                        type_description(builder, under()),
                        builder.string(" cannot be referenced on this target: a borrow of it cannot " + what),
                    ),
                ),
            ),
        )

    copied = and_bool(
        builder,
        builder.not_(inner_field(builder, "declared")),
        and_bool(
            builder,
            and_bool(
                builder,
                builder.not_(has_owned(builder, inner_field(builder, "owned"))),
                builder.not_(has_aspect_type(builder, xx(builder), under(), drop_aspect(builder))),
            ),
            # the reference held at a place already (a composite's part bound where the composite stores it) is
            # bound as the pointer it is there: the composite's type holds the borrow
            builder.not_(is_reference_place(builder, under(), argument(builder, "cv"), inner_field(builder, "kind"))),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("borrow_type"),
            builder.module_builder.eval_aspect_bind(),
            entry(
                "bind",
                body(
                    builder,
                    no_reference(bind_result_type, "be bound"),
                    builder.let("__copied", copied),
                    builder.let(
                        "bound",
                        builder.module_builder.labeled(
                            "__bind_result",
                            builder.sequence(
                                builder.if_only(
                                    builder.use("__copied"),
                                    builder.sequence(
                                        *under_bind(
                                            builder,
                                            "reference",
                                            under(),
                                            bind_result_type,
                                            between=[
                                                builder.let(
                                                    "__use",
                                                    use_(borrow_kind(builder, False), bind_result_type, "borrow bind"),
                                                ),
                                                release(),
                                            ],
                                            value=reference_read_in_method(
                                                builder,
                                                under(),
                                                argument(builder, "cv"),
                                                inner_field(builder, "kind"),
                                                bind_result_type,
                                            ),
                                        ),
                                        builder.module_builder.return_to("__bind_result", builder.use("bound")),
                                    ),
                                ),
                                # the reservation stays until the binding has taken it over (`borrow_as` below
                                # keeps the stake's own path: a landing's join over several paths of one root)
                                *under_bind(
                                    builder,
                                    "reference",
                                    ref_type(builder, under(), inner_field(builder, "kind")),
                                    bind_result_type,
                                    between=[
                                        builder.let(
                                            "__use", use_(borrow_kind(builder, False), bind_result_type, "borrow bind")
                                        )
                                    ],
                                    value=unwrap_method(
                                        builder,
                                        reference_materialize_eresult(
                                            builder, under(), argument(builder, "cv"), inner_field(builder, "kind")
                                        ),
                                        bind_result_type,
                                    ),
                                ),
                                builder.module_builder.return_to("__bind_result", builder.use("bound")),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.use("__copied"),
                        return_method(builder, builder.eresult_ok(bind_result_type, builder.use("bound"))),
                    ),
                    builder.let("id", builder.call_method(tracker(builder), "next_id", builder.tuple())),
                    # the binding borrows what the reference's reservation covered (its root at the reference's kind,
                    # at the stake's path: `borrow_as` reads it, so the reservation ends only after) under its own id
                    builder.if_else(
                        builder.not_(has_origin(builder, inner_field(builder, "origin"))),
                        release(),
                        builder.sequence(
                            builder.let(
                                "__borrowed",
                                unwrap_method(
                                    builder,
                                    builder.call_method(
                                        tracker(builder),
                                        "borrow_as",
                                        builder.record(
                                            entry("xx", xx(builder)),
                                            entry("loc", loc(builder)),
                                            entry("root", origin_root(builder, inner_field(builder, "origin"))),
                                            entry("from", inner_field(builder, "held")),
                                            entry("to", builder.use("id")),
                                            entry("path", inner_field(builder, "path")),
                                            entry("kind", inner_field(builder, "kind")),
                                            entry("via", origin_via(builder, inner_field(builder, "origin"))),
                                            entry("how", builder.string("bound")),
                                        ),
                                    ),
                                    bind_result_type,
                                ),
                            ),
                            release(),
                        ),
                    ),
                    # The loans it holds besides its origin's (a function's result on its borrowed arguments'
                    # roots, a landing's other roots): registered where the value was made, the binding's from now on
                    # (it ends them).
                    builder.return_(
                        builder.eresult_ok(
                            bind_result_type,
                            builder.call(
                                builder.module_builder.eval_bind_result(),
                                builder.record(
                                    entry("code", builder.field(builder.use("bound"), "code")),
                                    entry(
                                        "binding",
                                        borrow_binding(
                                            builder.field(builder.use("bound"), "binding"),
                                            builder.use("id"),
                                            inner_field(builder, "loans"),
                                            alias=inner_field(builder, "payload"),
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # A parameter slot: the pointer type's binding over it, a root (no borrow of the caller's values is known).
    out.append(
        builder.implement_interface(
            builder.use("borrow_type"),
            builder.module_builder.eval_aspect_initial_bind(),
            entry(
                "initial_bind",
                body(
                    builder,
                    no_reference(binding_type(builder), "be a parameter"),
                    *under_initial_bind(
                        builder,
                        "reference",
                        ref_type(builder, under(), inner_field(builder, "kind")),
                        slot_retagged(builder, ref_type(builder, under(), inner_field(builder, "kind"))),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            binding_type(builder),
                            borrow_binding(
                                builder.use("bound"), builder.call_method(tracker(builder), "next_id", builder.tuple())
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # Passed to a call: the loans end once the call has its arguments (target_builder's `fn_call_impl`).
    out.append(
        builder.implement_interface(
            builder.use("borrow_type"),
            builder.field(builder.use("values"), "loans_aspect"),
            entry(
                "loans_end",
                body(
                    builder,
                    loans_release(builder, inner_field(builder, "loans")),
                    builder.return_(builder.field(inner_field(builder, "loans"), "len")),
                ),
            ),
        )
    )
    # Dropped unbound (a temporary: a discarded call result): the reservation and the loans end (released through the
    # roots' handles in the drop's context: the live scope).
    out.append(
        builder.implement_interface(
            builder.use("borrow_type"),
            builder.use("drop_aspect"),
            entry(
                "drop",
                body(
                    builder,
                    release_all(),
                    builder.return_(builder.eresult_ok(code_type(builder), code_none(builder, loc(builder)))),
                ),
            ),
        )
    )
    # Consuming the value (it becomes a dynamic operand) is a plain use of it (`to_plain`: the same refusals as the
    # cast to the under); the under type converts it.
    consume_interface = aspect_interface(builder, "consume_dynamic")
    out.append(
        builder.implement_interface(
            builder.use("borrow_type"),
            consume_interface,
            # A dynamic operand (the dynamic target's register for an argument, a result, a stored value): the
            # reference is kept past its expression (`materialize`: the value model keeps an object reference, refuses
            # a mutable reference to a slot value), and the register is the reference type's; the reservation and the
            # loans end as for any consumed value.
            entry(
                "to_dynamic",
                body(
                    builder,
                    builder.let(
                        "__operand_use", use_(inner_field(builder, "kind"), code_value_type(builder), "borrow operand")
                    ),
                    release_all(),
                    builder.let("__rt", ref_type(builder, under(), inner_field(builder, "kind"))),
                    builder.let(
                        "materialized",
                        reference_materialize_in_method(
                            builder,
                            under(),
                            argument(builder, "cv"),
                            inner_field(builder, "kind"),
                            builder.use("__rt"),
                            code_value_type(builder),
                        ),
                    ),
                    builder.return_(
                        interface_call(
                            builder,
                            consume_interface,
                            "to_dynamic",
                            aspect_of_type(builder, xx(builder), builder.use("__rt"), consume_interface),
                            record_xx_loc(builder, entry("cv", builder.use("materialized"))),
                        )
                    ),
                ),
            ),
        )
    )
    # The host functions the conversions call (defined above): whether `dest_type` names a reservation, holds one,
    # lends its loans (`destination_*_expression`), and a conversion's landing (`land_statement`).
    for name, predicate in [
        ("destination_names", destination_names_expression),
        ("destination_holds", destination_holds_expression),
        ("destination_lends", destination_lends_expression),
    ]:
        function_implementation(builder, out, "host_borrow_" + name, body(builder, builder.return_(predicate())))
    function_implementation(
        builder,
        out,
        "host_is_borrow_type",
        body(builder, builder.return_(_is_borrow_type_expression(builder, argument(builder, "type")))),
    )
    function_implementation(
        builder,
        out,
        "host_is_borrow_type_over",
        body(
            builder,
            builder.return_(is_borrow_type_over(builder, argument(builder, "under"), argument(builder, "type"))),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_borrow_land",
        body(
            builder,
            builder.let("inner", argument(builder, "inner")),
            land_statement(builder.tuple()),
            builder.return_(builder.eresult_ok(builder.tuple(), builder.tuple())),
        ),
    )
    _borrow_binding_implementation(builder, out)


def _borrow_binding_implementation(builder, out):
    """The borrow binding `borrow_binding`. Loading one bound from a rooted reference (it has an origin:
    `let t = x.f as mut`) yields a REBORROW with the bound reference's provenance (the borrowed place's root and path,
    the binding added to its `via`: what derives from it never conflicts with the binding's own borrow of the place),
    holding a reservation of that place: the binding is a holder of its own stake on the root (ended when it drops), not
    a root, so what is reached through it borrows the place itself and can outlive the binding (a block's or function's
    result, as Rust's `&mut t.data` through `t: &mut T` lives as long as the borrow of the place, not the local), never
    the place. Only a binding without an origin (a borrow parameter: the callee sees nothing past it) is itself a root:
    loading it yields the reference rooted at it, holding a reservation of the binding. An `alias` (a `match` payload
    read in place: `borrow_type`'s `payload`) is read in place, not materialized. Dropping the binding ends its borrow
    (refused while something derived from a root binding is borrowed) and nothing else: the referent belongs to its
    owner, so the under's binding (a composite's parts bound through their own types) drops nothing.
    """

    def inner_borrow_field(field_name):
        return borrow_field(builder, inner_field(builder, "borrow_type"), field_name)

    def borrow_binding(inner, state, binding_loans=None):
        return construct(
            builder,
            "borrow_binding",
            entry("inner", inner),
            entry("borrow_type", inner_field(builder, "borrow_type")),
            entry("state", state),
            entry("id", inner_field(builder, "id")),
            entry(
                "binding_loans", binding_loans if binding_loans is not None else inner_field(builder, "binding_loans")
            ),
            entry("alias", inner_field(builder, "alias")),
        )

    def through():
        """Whether loading yields a reborrow of the bound reference's place (the binding has an origin)."""
        return has_origin(builder, inner_borrow_field("origin"))

    def aliased():
        """Whether loading yields the bound reference read in place (an alias of a place with a root)."""
        return and_bool(builder, inner_field(builder, "alias"), through())

    def self_root():
        """The binding as a root: its id and the handle the use was given."""
        return root_reference(builder, inner_field(builder, "id"), argument(builder, "setter"))

    out.append(
        builder.implement_interface(
            builder.use("borrow_binding"),
            object_type(builder, "root_interface"),
            entry("tracked", inner_field(builder, "state")),
            entry("retracked", borrow_binding(inner_field(builder, "inner"), builder.use("arg"))),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("borrow_binding"),
            binding_type(builder),
            entry(
                "use",
                body(
                    builder,
                    # the reservation: of the borrowed place (a reborrow), or of the binding (a root)
                    builder.let(
                        "rid",
                        builder.if_else(
                            through(),
                            load_held(
                                builder,
                                origin_root(builder, inner_borrow_field("origin")),
                                inner_borrow_field("path"),
                                code_value_type(builder),
                            ),
                            load_held(builder, self_root(), empty_path(builder), code_value_type(builder)),
                        ),
                    ),
                    builder.let("__use_via", builder.list_new(int_type(builder))),
                    builder.if_only(
                        through(),
                        builder.foreach(
                            origin_via(builder, inner_borrow_field("origin")),
                            "__vi",
                            builder.push(builder.use("__use_via"), builder.use("__vi")),
                        ),
                    ),
                    builder.push(builder.use("__use_via"), inner_field(builder, "id")),
                    # the level its references carry: the bound type's declared level (a function's parameter),
                    # else the one its own provenance carries (a binding of a reference reached from one)
                    builder.let(
                        "carried_level",
                        builder.if_else(
                            builder.field(inner_borrow_field("level"), "is_some"),
                            builder.option_some(
                                int_type(builder), builder.field(inner_borrow_field("level"), "value", "level")
                            ),
                            builder.if_else(
                                has_origin(builder, inner_borrow_field("origin")),
                                origin_level(builder, inner_borrow_field("origin")),
                                builder.option_none(int_type(builder)),
                            ),
                        ),
                    ),
                    builder.let(
                        "__loan",
                        binding_use(
                            builder,
                            inner_field(builder, "inner"),
                            construct(
                                builder,
                                "borrow_binding_setter",
                                entry("setter", argument(builder, "setter")),
                                entry("borrow_type", inner_field(builder, "borrow_type")),
                                entry("id", inner_field(builder, "id")),
                                entry("binding_loans", inner_field(builder, "binding_loans")),
                                entry("alias", inner_field(builder, "alias")),
                            ),
                            argument(builder, "code"),
                        ),
                    ),
                    builder.return_(
                        retag_use(
                            builder,
                            # a binding's reference is one kept past the expression that made it: the target's kept
                            # form (`materialize`: on the value model no longer the place it was made from, so a
                            # replacement through it is refused); an alias is the matched place read in place
                            builder.if_else(
                                aliased(),
                                builder.use("__loan"),
                                use_then(
                                    builder,
                                    builder.use("__loan"),
                                    lambda use_value: reference_materialize_eresult(
                                        builder, inner_borrow_field("under"), use_value, inner_borrow_field("kind")
                                    ),
                                    code_value_type(builder),
                                ),
                            ),
                            borrow_type(
                                builder,
                                inner_borrow_field("kind"),
                                inner_borrow_field("under"),
                                inner_borrow_field("owned"),
                                builder.boolean(False),
                                builder.if_else(
                                    through(),
                                    origin_of(
                                        builder,
                                        origin_root(builder, inner_borrow_field("origin")),
                                        builder.use("carried_level"),
                                        builder.use("__use_via"),
                                    ),
                                    origin_of(builder, self_root(), builder.use("carried_level")),
                                ),
                                builder.if_else(through(), inner_borrow_field("path"), empty_path(builder)),
                                builder.option_some(int_type(builder), builder.use("rid")),
                            ),
                        )
                    ),
                ),
            ),
            entry(
                "drop",
                body(
                    builder,
                    builder.let(
                        "__rd",
                        root_drop_in_method(
                            builder,
                            inner_field(builder, "state"),
                            builder.concatenate(
                                builder.string("dropped (borrow of "),
                                type_description(builder, inner_borrow_field("under")),
                                builder.string(")"),
                            ),
                            code_type(builder),
                        ),
                    ),
                    # its borrow of its root ends, and its loans (each its stake on its root)
                    _unreserve(
                        builder,
                        inner_borrow_field("origin"),
                        builder.if_else(
                            has_origin(builder, inner_borrow_field("origin")),
                            builder.option_some(int_type(builder), inner_field(builder, "id")),
                            builder.option_none(int_type(builder)),
                        ),
                    ),
                    loans_release(builder, inner_field(builder, "binding_loans")),
                    builder.return_(builder.eresult_ok(code_type(builder), code_none(builder, loc(builder)))),
                ),
            ),
            entry(
                "fork",
                borrow_binding(
                    target_builder.fork_inner(builder, binding_type(builder), inner_field(builder, "inner")),
                    inner_field(builder, "state"),
                ),
            ),
            entry(
                "merge",
                body(
                    builder,
                    builder.let("inners", builder.list_new(binding_type(builder))),
                    builder.foreach(
                        argument(builder, "others"),
                        "other",
                        builder.push(
                            builder.use("inners"),
                            builder.call_method(
                                reinterpret(builder, builder.use("other"), "borrow_binding"), "inner", builder.tuple()
                            ),
                        ),
                    ),
                    *states_merge(
                        builder,
                        inner_field(builder, "state"),
                        argument(builder, "others"),
                        "borrow_binding",
                        "merged_state",
                    ),
                    # the loans the merged binding holds: every branch's (each branch's value registered its own
                    # ids; each is a live stake until this binding ends)
                    builder.let("merged_loans", builder.list_new(loan_type(builder))),
                    loans_add(
                        builder, builder.use("merged_loans"), inner_field(builder, "binding_loans"), "__merged_loan"
                    ),
                    builder.foreach(
                        argument(builder, "others"),
                        "other",
                        loans_add(
                            builder,
                            builder.use("merged_loans"),
                            builder.call_method(
                                reinterpret(builder, builder.use("other"), "borrow_binding"),
                                "binding_loans",
                                builder.tuple(),
                            ),
                            "__merged_loan",
                        ),
                    ),
                    builder.let(
                        "merged",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                binding_type(builder),
                                "merge",
                                inner_field(builder, "inner"),
                                record_xx_loc(builder, entry("others", builder.use("inners"))),
                            ),
                            binding_type(builder),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            binding_type(builder),
                            borrow_binding(
                                builder.use("merged"), builder.use("merged_state"), builder.use("merged_loans")
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("borrow_binding_setter"),
            setter_type(builder),
            entry("get", setter_get_inner(builder, inner_field(builder, "setter"), "borrow_binding")),
            # the binding as it is now keeps its tracker state (the current fork's)
            entry(
                "set",
                setter_set_inner(
                    builder,
                    inner_field(builder, "setter"),
                    "borrow_binding",
                    lambda current: construct(
                        builder,
                        "borrow_binding",
                        entry("inner", argument(builder, "new_binding")),
                        entry("borrow_type", inner_field(builder, "borrow_type")),
                        entry("state", builder.call_method(current, "state", builder.tuple())),
                        entry("id", inner_field(builder, "id")),
                        entry("binding_loans", inner_field(builder, "binding_loans")),
                        entry("alias", inner_field(builder, "alias")),
                    ),
                    argument(builder, "drop_modified"),
                ),
            ),
        )
    )


def _payload_borrow_binding(builder, inner, state, ids):
    """An `payload_borrow_binding` over `inner` with this one's (`in_`) types and id."""
    return construct(
        builder,
        "payload_borrow_binding",
        entry("inner", inner),
        entry("type", inner_field(builder, "type")),
        entry("element", inner_field(builder, "element")),
        entry("state", state),
        entry("id", inner_field(builder, "id")),
        entry("ids", ids),
    )


def _payload_borrow_binding_implementation(builder, out):
    """The payload borrow binding `payload_borrow_binding` (`payload_borrow_bind`): loading it yields the bound value as
    its type, whose payload (read by `match`) is the borrow `element` with its origin, so binding the payload borrows
    that root again; dropping it ends the borrows it registered on the root (nothing of the value drops: a borrow owns
    nothing). The binding is no root: what is read through it carries the payload's origin."""

    def element_origin():
        return borrow_field(builder, inner_field(builder, "element"), "origin")

    out.append(
        builder.implement_interface(
            builder.use("payload_borrow_binding"),
            object_type(builder, "root_interface"),
            entry("tracked", inner_field(builder, "state")),
            entry(
                "retracked",
                _payload_borrow_binding(
                    builder, inner_field(builder, "inner"), builder.use("arg"), inner_field(builder, "ids")
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("payload_borrow_binding"),
            binding_type(builder),
            entry(
                "use",
                builder.sequence(
                    builder.return_(
                        retag_use(
                            builder,
                            binding_use(
                                builder,
                                inner_field(builder, "inner"),
                                construct(
                                    builder,
                                    "payload_borrow_setter",
                                    entry("setter", argument(builder, "setter")),
                                    entry("type", inner_field(builder, "type")),
                                    entry("element", inner_field(builder, "element")),
                                    entry("id", inner_field(builder, "id")),
                                    entry("ids", inner_field(builder, "ids")),
                                ),
                                argument(builder, "code"),
                            ),
                            inner_field(builder, "type"),
                        )
                    ),
                ),
            ),
            entry(
                "drop",
                body(
                    builder,
                    builder.let(
                        "__rd",
                        root_drop_in_method(
                            builder,
                            inner_field(builder, "state"),
                            builder.concatenate(
                                builder.string("dropped ("),
                                type_description(builder, inner_field(builder, "type")),
                                builder.string(")"),
                            ),
                            code_type(builder),
                        ),
                    ),
                    builder.foreach(
                        inner_field(builder, "ids"),
                        "__pi",
                        _unreserve(
                            builder, element_origin(), builder.option_some(int_type(builder), builder.use("__pi"))
                        ),
                    ),
                    builder.return_(builder.eresult_ok(code_type(builder), code_none(builder, loc(builder)))),
                ),
            ),
            entry(
                "fork",
                _payload_borrow_binding(
                    builder,
                    target_builder.fork_inner(builder, binding_type(builder), inner_field(builder, "inner")),
                    inner_field(builder, "state"),
                    inner_field(builder, "ids"),
                ),
            ),
            entry(
                "merge",
                body(
                    builder,
                    builder.let("inners", builder.list_new(binding_type(builder))),
                    builder.foreach(
                        argument(builder, "others"),
                        "other",
                        builder.push(
                            builder.use("inners"),
                            builder.call_method(
                                reinterpret(builder, builder.use("other"), "payload_borrow_binding"),
                                "inner",
                                builder.tuple(),
                            ),
                        ),
                    ),
                    *states_merge(
                        builder,
                        inner_field(builder, "state"),
                        argument(builder, "others"),
                        "payload_borrow_binding",
                        "merged_state",
                    ),
                    builder.let(
                        "merged",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                binding_type(builder),
                                "merge",
                                inner_field(builder, "inner"),
                                record_xx_loc(builder, entry("others", builder.use("inners"))),
                            ),
                            binding_type(builder),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            binding_type(builder),
                            _payload_borrow_binding(
                                builder, builder.use("merged"), builder.use("merged_state"), inner_field(builder, "ids")
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("payload_borrow_setter"),
            setter_type(builder),
            entry("get", setter_get_inner(builder, inner_field(builder, "setter"), "payload_borrow_binding")),
            # the binding as it is now keeps its tracker state (the current fork's)
            entry(
                "set",
                setter_set_inner(
                    builder,
                    inner_field(builder, "setter"),
                    "payload_borrow_binding",
                    lambda current: _payload_borrow_binding(
                        builder,
                        argument(builder, "new_binding"),
                        builder.call_method(current, "state", builder.tuple()),
                        inner_field(builder, "ids"),
                    ),
                    argument(builder, "drop_modified"),
                ),
            ),
        )
    )


def payload_borrow_bind(builder, out, object_name, under, element):
    """`bind` and `initial_bind` of the type `object_name` whose values hold a borrow as a payload (an option of a
    borrow, a union with one): `under` its representation's type, `element` the payload's borrow type (expressions over
    `object_name`'s fields; the client binds this module's exports, `bind_exports`). The value binds as its
    representation, wrapped by an `payload_borrow_binding`: binding it borrows the payload's origin at its kind and path
    (refused while that conflicts; the root cannot drop, move or be reassigned while the binding lives), so the value
    cannot outlive what it borrows and `match`ing the binding yields the tracked borrow. A parameter of the type
    registers nothing: the caller holds its argument for the call (values.atz's `argument_aspect`)."""
    bind_result_type = builder.module_builder.types_bind_result()

    def wrapped(inner, ids):
        return construct(
            builder,
            "payload_borrow_binding",
            entry("inner", inner),
            entry("type", outer(builder)),
            entry("element", element),
            entry("state", builder.call_method(tracker(builder), "state_new", builder.tuple())),
            entry("id", builder.use("id")),
            entry("ids", ids),
        )

    def fresh():
        return [
            builder.let("id", builder.call_method(tracker(builder), "next_id", builder.tuple())),
            builder.let("ids", builder.list_new(int_type(builder))),
        ]

    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_bind(),
            entry(
                "bind",
                body(
                    builder,
                    *under_bind(builder, "payload borrow", under, bind_result_type),
                    *fresh(),
                    builder.if_only(
                        has_origin(builder, borrow_type_field(builder, element, "origin")),
                        builder.sequence(
                            builder.let(
                                "__borrow",
                                unwrap_method(
                                    builder,
                                    builder.call_method(
                                        tracker(builder),
                                        "borrow",
                                        builder.record(
                                            entry("xx", xx(builder)),
                                            entry("loc", loc(builder)),
                                            entry(
                                                "root",
                                                origin_root(builder, borrow_type_field(builder, element, "origin")),
                                            ),
                                            entry("path", borrow_type_field(builder, element, "path")),
                                            entry("kind", borrow_type_field(builder, element, "kind")),
                                            entry("id", builder.use("id")),
                                            entry(
                                                "via",
                                                origin_via(builder, borrow_type_field(builder, element, "origin")),
                                            ),
                                        ),
                                    ),
                                    bind_result_type,
                                ),
                            ),
                            builder.push(builder.use("ids"), builder.use("id")),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            bind_result_type,
                            builder.call(
                                builder.module_builder.eval_bind_result(),
                                builder.record(
                                    entry("code", builder.field(builder.use("bound"), "code")),
                                    entry(
                                        "binding",
                                        wrapped(builder.field(builder.use("bound"), "binding"), builder.use("ids")),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_initial_bind(),
            entry(
                "initial_bind",
                body(
                    builder,
                    *under_initial_bind(builder, "payload borrow", under, argument(builder, "slot")),
                    *fresh(),
                    builder.return_(
                        builder.eresult_ok(binding_type(builder), wrapped(builder.use("bound"), builder.use("ids")))
                    ),
                ),
            ),
        )
    )


def _borrow_method(builder, out):
    """`borrow_method`: a bound method reached through a reference: its call borrows the receiver as the method's type
    declares (values.atz's `method_kind_aspect`) and gives a `borrow` result the receiver's provenance and reservation
    (`held`) and its capability, shared when the method only shares its receiver (`method_self_shared`: a shared value's
    element, say); a value result ends the reservation (the receiver is consumed by the call)."""
    false_value = builder.module_builder.as_(builder.boolean(False), bool_type(builder))
    self_type(
        builder,
        out,
        "borrow_method",
        builder.concatenate(
            builder.string("tracked "),
            type_description(builder, code_value_value_type(builder, inner_field(builder, "method_code_value"))),
        ),
        builder.aspect_dispatch(aspect_id(builder, "function")),
        false_value,
        cast_to_panic(builder),
        false_value,
        cast_to_panic(builder),
        false_value,
    )

    def method_type():
        return code_value_value_type(builder, inner_field(builder, "method_code_value"))

    def function_aspect():
        return aspect_of_type(builder, xx(builder), method_type(), aspect_interface(builder, "function"))

    out.append(
        builder.implement_interface(
            builder.use("borrow_method"),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    builder.let(
                        "kinds",
                        interface_call_no_argument(
                            builder,
                            _method_kind_interface(builder),
                            "method_kinds",
                            aspect_of_type(builder, xx(builder), method_type(), _method_kind_interface(builder)),
                        ),
                    ),
                    builder.let("self_kind", builder.field(builder.use("kinds"), "self")),
                    builder.if_only(
                        and_bool(
                            builder,
                            method_self_is(builder, builder.use("self_kind"), "mut"),
                            builder.not_(is_mutable(builder, inner_field(builder, "capability"))),
                        ),
                        return_method(
                            builder,
                            error_code_value(
                                builder,
                                loc(builder),
                                builder.concatenate(
                                    type_description(builder, method_type()),
                                    builder.string(" mutates its receiver, reached through a shared reference"),
                                ),
                            ),
                        ),
                    ),
                    # the receiver is held as a borrow for the call under its reservation or a new one
                    # (`receiver_held`), in two phases as in Rust: shared while the inner call converts the arguments
                    # (`promote_in_method`: checked against the live borrows), and for a `mut` self promoted to mutable
                    # once it has them (checked against the borrows still live: a bound element reference, say; one
                    # consumed by the conversion, `v.push(v.at(0))`, is gone); meanwhile the awaited promotion is
                    # registered with the tracker (`activate`), which refuses an argument holding a borrow of the
                    # receiver for the call (`argument_hold`). The result derives from `receiver_held` or ends it below.
                    builder.let(
                        "tracked",
                        and_bool(
                            builder,
                            builder.not_(method_self_is(builder, builder.use("self_kind"), "inherit")),
                            has_origin(builder, inner_field(builder, "origin")),
                        ),
                    ),
                    builder.let(
                        "receiver_held",
                        builder.if_else(
                            builder.use("tracked"),
                            builder.option_some(
                                int_type(builder),
                                promote_in_method(
                                    builder,
                                    inner_field(builder, "origin"),
                                    inner_field(builder, "held"),
                                    inner_field(builder, "path"),
                                    borrow_kind(builder, False),
                                    "receiver",
                                    code_value_type(builder),
                                ),
                            ),
                            inner_field(builder, "held"),
                        ),
                    ),
                    builder.let(
                        "activates",
                        and_bool(
                            builder, builder.use("tracked"), method_self_is(builder, builder.use("self_kind"), "mut")
                        ),
                    ),
                    builder.if_only(
                        builder.use("activates"),
                        builder.sequence(
                            builder.let(
                                "__act",
                                builder.call_method(
                                    tracker(builder),
                                    "activate",
                                    builder.record(
                                        entry("loc", loc(builder)),
                                        entry(
                                            "root",
                                            builder.field(origin_root(builder, inner_field(builder, "origin")), "id"),
                                        ),
                                        entry("path", inner_field(builder, "path")),
                                        entry("id", builder.field(builder.use("receiver_held"), "value")),
                                    ),
                                ),
                            )
                        ),
                    ),
                    builder.let(
                        "call_result",
                        interface_call(
                            builder,
                            aspect_interface(builder, "function"),
                            "call",
                            function_aspect(),
                            record_xx_loc(
                                builder,
                                entry("function", inner_field(builder, "method_code_value")),
                                entry("argument", argument(builder, "argument")),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.use("activates"),
                        builder.sequence(
                            builder.let(
                                "__deactivated",
                                builder.call_method(
                                    tracker(builder),
                                    "deactivate",
                                    builder.record(entry("id", builder.field(builder.use("receiver_held"), "value"))),
                                ),
                            )
                        ),
                    ),
                    builder.let("result", unwrap_code_value_method(builder, builder.use("call_result"))),
                    builder.if_only(
                        builder.use("activates"),
                        builder.sequence(
                            builder.let(
                                "__pm",
                                promote_in_method(
                                    builder,
                                    inner_field(builder, "origin"),
                                    builder.use("receiver_held"),
                                    inner_field(builder, "path"),
                                    borrow_kind(builder, True),
                                    "receiver",
                                    code_value_type(builder),
                                ),
                            )
                        ),
                    ),
                    builder.let(
                        "is_borrow", method_result_is_borrow(builder, builder.field(builder.use("kinds"), "result"))
                    ),
                    builder.if_only(
                        builder.not_(builder.use("is_borrow")),
                        builder.sequence(
                            _unreserve_call(builder, inner_field(builder, "origin"), builder.use("receiver_held")),
                            loans_release(builder, inner_field(builder, "loans")),
                        ),
                    ),
                    *call_result(
                        builder,
                        builder.if_else(
                            builder.use("is_borrow"),
                            wrap_in_method(
                                builder,
                                builder.use("result"),
                                builder.if_else(
                                    method_self_is(builder, builder.use("self_kind"), "shared"),
                                    borrow_kind(builder, False),
                                    inner_field(builder, "capability"),
                                ),
                                inner_field(builder, "origin"),
                                inner_field(builder, "path"),
                                builder.string_constant("*"),
                                builder.use("receiver_held"),
                                inner_field(builder, "loans"),
                                code_value_type(builder),
                            ),
                            builder.use("result"),
                        ),
                    ),
                ),
            ),
            entry(
                "exception_type",
                interface_call(
                    builder,
                    aspect_interface(builder, "function"),
                    "exception_type",
                    function_aspect(),
                    record_xx_loc(builder, entry("function", inner_field(builder, "method_code_value"))),
                ),
            ),
        )
    )


def _derive_functions(builder, out):
    """`lifetimes.ref({xx, loc, type})` / `lifetimes.mut(...)`: host functions (callable from host code with a
    context, like option.types) yielding the shared / mutable borrow type of `type` (an owner type, `owner_interface`:
    the reference reads as its under; any other type: as itself); `lifetimes.ref_type(T)` / `lifetimes.mut_type(T)`: the
    same as constant functions, for a module's own bindings (`ropt_ref = lt.ref_type(ropt_t)`: a borrow type of a plain
    record, a union or an owner, declared where the module declares its types)."""

    def borrow_type_of():
        """The module function both host functions run: the borrow type of kind `kind` of `type`."""
        return target_builder.module_function(
            builder,
            "borrow_type_of",
            [
                ("xx", builder.types_expr_context),
                ("loc", builder.types_loc),
                ("type", lambda: eval_type(builder)),
                ("kind", lambda: borrow_kind_type(builder)),
            ],
            lambda: eval_type(builder),
            lambda: (
                body(
                    builder,
                    builder.let("__ho", has_aspect(builder, xx(builder), argument(builder, "type"), "owner_interface")),
                    # the under: the end of the chain of owners (an owned union's view is an owner over its tuple)
                    builder.let("__under", builder.record(entry("value", argument(builder, "type")))),
                    builder.module_builder.labeled(
                        "__ch",
                        builder.module_builder.loop(
                            builder.sequence(
                                builder.if_only(
                                    builder.not_(
                                        has_aspect(
                                            builder,
                                            xx(builder),
                                            builder.field(builder.use("__under"), "value"),
                                            "owner_interface",
                                        )
                                    ),
                                    builder.module_builder.return_label("__ch"),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("__under"), "value"),
                                    aspect_call(
                                        builder,
                                        xx(builder),
                                        builder.field(builder.use("__under"), "value"),
                                        "owner_interface",
                                        "under",
                                    ),
                                ),
                            )
                        ),
                    ),
                    builder.return_(
                        borrow_type(
                            builder,
                            argument(builder, "kind"),
                            builder.field(builder.use("__under"), "value"),
                            builder.if_else(
                                builder.use("__ho"),
                                builder.option_some(eval_type(builder), argument(builder, "type")),
                                builder.option_none(eval_type(builder)),
                            ),
                            builder.boolean(True),
                            no_origin(builder),
                            empty_path(builder),
                            builder.option_none(int_type(builder)),
                        )
                    ),
                )
            ),
        )

    for name, mutable in [("host_reference", False), ("host_mutable", True)]:
        function_definition(
            builder,
            out,
            TARGET,
            name,
            builder.record(
                entry("xx", builder.types_expr_context()),
                entry("loc", builder.types_loc()),
                entry("type", eval_type(builder)),
            ),
            eval_type(builder),
        )
        function_implementation(
            builder,
            out,
            name,
            body(
                builder,
                builder.return_(
                    target_builder.module_function_call(
                        builder,
                        borrow_type_of(),
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("type", argument(builder, "type")),
                        entry("kind", borrow_kind(builder, mutable)),
                    )
                ),
            ),
        )
    for name, mutable in [("ref_type", False), ("mut_type", True)]:
        label = "lifetimes." + name
        target_builder.const_function(
            builder,
            out,
            name + "_definition",
            label,
            body(
                builder,
                builder.let("argument_value", argument(builder, "argument")),
                builder.if_only(
                    builder.not_(code_value_has_value(builder, builder.use("argument_value"))),
                    return_method(builder, error_code_value(builder, loc(builder), label + ": argument has no value")),
                ),
                *target_builder.const_type_argument(builder, label, builder.use("argument_value"), "under"),
                builder.return_(
                    ok_code_value(
                        builder,
                        unwrap_code_value_method(
                            builder,
                            target_builder.const_eval_in(
                                builder,
                                xx(builder),
                                loc(builder),
                                builder.stage(
                                    builder.lower(
                                        target_builder.host_call_record(
                                            builder,
                                            "host_mutable" if mutable else "host_reference",
                                            entry("xx", xx(builder)),
                                            entry("loc", loc(builder)),
                                            entry("type", builder.use("under")),
                                        )
                                    )
                                ),
                            ),
                        ),
                    )
                ),
            ),
            result="type",
            argument_spec="type",
        )


def definitions(builder, out):
    """The borrow objects and interfaces (`definer` is the module's define set)."""
    root_id = [entry("state", root_state_type(builder)), entry("id", int_type(builder))]
    define_interface(builder, out, "owner_interface", entry("under", eval_type(builder)))
    # A reference to an owned binding (destructor's `oref`): the owner type it refers to. Reached from a root (a part
    # of an owned record through a reference to it, the payload of a borrowed union), `host_wrap` makes it a borrow of
    # that owner at the root.
    define_interface(builder, out, "owner_reference_interface", entry("owner", eval_type(builder)))
    # A type whose values hold loans (destructor's owned types; a `lifetimes.call_of` result holds its borrowed
    # arguments'): `loans`, the roots, paths and kinds borrowed while a value lives, and `with_loans(loans)`, the same
    # type holding those instead.
    define_interface(
        builder,
        out,
        "loans_interface",
        entry("loans", builder.list_type(loan_type(builder))),
        ("with_loans", builder.list_type(loan_type(builder)), eval_type(builder)),
    )
    # A handle of a wrapper's own: a cell holding the inner binding, for a use that consumes it inside the wrapper
    # (its drop: what the destroy moves out of the inner is recorded in the cell, so the inner dropped after is the
    # inner as the destroy left it).
    define_object(builder, out, "binding_cell", "binding cell", builder.record(entry("value", binding_type(builder))))
    define_object(
        builder,
        out,
        "binding_cell_setter",
        "binding cell setter",
        builder.record(entry("cell", object_type(builder, "binding_cell"))),
    )
    borrow_fields = [entry(field, type_) for field, type_ in zip(BORROW_FIELDS, borrow_field_types(builder))]
    define_interface(builder, out, "borrow_type_interface", *borrow_fields)
    # the borrow type's data, the inner record its methods and host functions read
    out.append(builder.let("borrow_type_inner", builder.record(*borrow_fields)))
    define_object(builder, out, "borrow_type", "borrow type", builder.use("borrow_type_inner"))
    define_object(
        builder,
        out,
        "borrow_binding",
        "borrow binding",
        builder.record(
            entry("inner", binding_type(builder)),
            entry("borrow_type", eval_type(builder)),
            *root_id,
            entry("binding_loans", builder.list_type(loan_type(builder))),
            entry("alias", bool_type(builder)),
        ),
    )
    # the binding of a borrowed composite: the value as the reference holds it (a place, or the view it carries); the
    # setter carries no state: it reads the binding's as it is now
    define_object(
        builder,
        out,
        "borrow_binding_setter",
        "borrow binding setter",
        builder.record(
            entry("setter", setter_type(builder)),
            entry("borrow_type", eval_type(builder)),
            entry("id", int_type(builder)),
            entry("binding_loans", builder.list_type(loan_type(builder))),
            entry("alias", bool_type(builder)),
        ),
    )
    for field_name, field_type in [
        ("inner", binding_type(builder)),
        ("state", root_state_type(builder)),
        ("binding_loans", builder.list_type(loan_type(builder))),
    ]:
        out.append(
            builder.method_implementation(
                builder.use("borrow_binding"),
                field_name,
                builder.tuple(),
                builder.option_type_some(field_type),
                builder.module_builder.option_none_type(),
                builder.stage(inner_field(builder, field_name)),
            )
        )
    # The binding of a value whose payload is a borrow (an option of one, a union with one as a payload: a borrow
    # cast's result): `type` the value's type, `element` the payload's borrow type (its origin the borrowed root), `ids`
    # the borrows the binding registered on that root (`payload_borrow_bind`).
    payload_borrow_fields = [
        entry("type", eval_type(builder)),
        entry("element", eval_type(builder)),
        entry("id", int_type(builder)),
        entry("ids", builder.list_type(int_type(builder))),
    ]
    define_object(
        builder,
        out,
        "payload_borrow_binding",
        "payload borrow binding",
        builder.record(entry("inner", binding_type(builder)), *root_id[:1], *payload_borrow_fields),
    )
    define_object(
        builder,
        out,
        "payload_borrow_setter",
        "payload borrow binding setter",
        builder.record(entry("setter", setter_type(builder)), *payload_borrow_fields),
    )
    for field_name, field_type in [("inner", binding_type(builder)), ("state", root_state_type(builder))]:
        out.append(
            builder.method_implementation(
                builder.use("payload_borrow_binding"),
                field_name,
                builder.tuple(),
                builder.option_type_some(field_type),
                builder.module_builder.option_none_type(),
                builder.stage(inner_field(builder, field_name)),
            )
        )
    provenance = [
        entry("capability", borrow_kind_type(builder)),
        entry("origin", optional_origin_type(builder)),
        entry("path", path_type(builder)),
        entry("held", optional_int_type(builder)),
        entry("loans", builder.list_type(loan_type(builder))),
    ]
    define_object(
        builder,
        out,
        "borrow_union",
        "tracked match",
        builder.record(
            entry("inner", aspect_interface(builder, "union")),
            entry("through", optional_type_type(builder)),
            *provenance,
        ),
    )
    define_object(
        builder,
        out,
        "borrow_method",
        "tracked method",
        builder.record(entry("method_code_value", code_value_type(builder)), *provenance),
    )
    define_interface(builder, out, "unchecked_borrow_interface", entry("borrow_type", eval_type(builder)))
    define_object(
        builder, out, "unchecked_borrow", "unchecked borrow", builder.record(entry("borrow_type", eval_type(builder)))
    )
    define_object(
        builder,
        out,
        "borrow_raw",
        "borrow raw read",
        builder.record(
            entry("under", eval_type(builder)),
            entry("self", code_value_type(builder)),
            entry("origin", optional_origin_type(builder)),
            entry("path", path_type(builder)),
            entry("held", optional_int_type(builder)),
        ),
    )


def build(builder, out):
    """The hooks, the borrow types' aspects and `ref`/`mut` (`host_reference`/`host_mutable`); after `definitions` and
    the `tracker` let."""
    target_builder.method(
        builder, out, "binding_cell", "get", builder.tuple(), binding_type(builder), inner_field(builder, "value")
    )
    target_builder.method(
        builder,
        out,
        "binding_cell",
        "put",
        binding_type(builder),
        builder.tuple(),
        builder.sequence(
            builder.module_builder.set(inner_field(builder, "value"), builder.use("arg")),
            builder.return_(builder.tuple()),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("binding_cell_setter"),
            setter_type(builder),
            entry(
                "get",
                builder.option_some(
                    binding_type(builder), builder.call_method(inner_field(builder, "cell"), "get", builder.tuple())
                ),
            ),
            entry(
                "set",
                body(
                    builder,
                    builder.call_method(inner_field(builder, "cell"), "put", argument(builder, "new_binding")),
                    builder.return_(builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
                ),
            ),
        )
    )
    _reference_functions(builder, out)
    _host_functions(builder, out)
    _borrow_type_implementation(builder, out)
    _borrow_method(builder, out)
    _borrow_union_implementation(builder, out)
    _borrow_raw(builder, out)
    _borrow_unchecked(builder, out)
    _payload_borrow_binding_implementation(builder, out)
    _derive_functions(builder, out)


VALUE_EXPORTS = [
    "tracker",
    "raw_key",
    "host_concatenate",
    "host_use",
    "host_wrap",
    "borrow_type_identity_id",
    "owner_interface_id",
    "owner_reference_interface_id",
    "loans_interface_id",
]
TYPE_EXPORTS = ["borrow_type_interface", "owner_interface", "owner_reference_interface", "loans_interface"]
# The tracker's interfaces of a root binding (`root_interface`: its own state) and a level holder (`holder_interface`):
# the sets' module defines them (lifetimes.py); the sys layers' root bindings (destructor's, a bound union's) implement
# them.
SYS_TYPE_EXPORTS = ["root_interface", "holder_interface"]
NEW_EXPORTS = [
    "borrow_type",
    "borrow_union",
    "borrow_raw",
    "binding_cell",
    "binding_cell_setter",
    "unchecked_borrow",
    "payload_borrow_binding",
]
# What lifetimes.atz (the public surface) re-exports of these: the interfaces and the ids recognizing the borrow and
# owner types; the tracker, the hooks, the object constructors, the tracker interfaces and the `raw` key are the sys
# surface's alone.
PUBLIC_EXPORTS = [
    "borrow_type_identity_id",
    "owner_interface_id",
    "owner_reference_interface_id",
    "loans_interface_id",
    *TYPE_EXPORTS,
]


def exports(builder):
    """The fields lifetimes.atz exports for destructor.atz: the tracker, the hooks and ids as they are, the
    interfaces as their types, the objects as their constructors."""
    return (
        [entry(name, builder.use(name)) for name in VALUE_EXPORTS]
        + [entry(name, object_type(builder, name)) for name in TYPE_EXPORTS + SYS_TYPE_EXPORTS]
        + [entry(name + "_new", builder.field(builder.use(name), "new")) for name in NEW_EXPORTS]
        + [
            entry(name, builder.use(name))
            for name in REFERENCE_FUNCTIONS + PREDICATE_FUNCTIONS + RELEASE_FUNCTIONS + FIELD_FUNCTIONS
        ]
    )


def bind_exports(builder, out, library):
    """Statements binding what `exports` exported from the imported module `library` (an expression) under the names the
    builders here use: an interface as `{type}`, an object as `{new}`."""
    for name in VALUE_EXPORTS:
        out.append(builder.let(name, builder.field(library, name)))
    # The host functions among them fail (fn_fails in `_host_functions`): their calls here are unwrapped too.
    target_builder.fails_imported(builder, "host_concatenate", code_type(builder))
    target_builder.fails_imported(builder, "host_use", int_type(builder), boxed=builder.module_builder.types_int_box())
    target_builder.fails_imported(builder, "host_wrap", code_value_type(builder))
    for name in TYPE_EXPORTS + SYS_TYPE_EXPORTS:
        out.append(builder.let(name, builder.record(entry("type", builder.field(library, name)))))
    for name in NEW_EXPORTS:
        out.append(builder.let(name, builder.record(entry("new", builder.field(library, name + "_new")))))


LEVELED_SPECIFICATION = ("record", [("level", "int"), ("type", "type")])


def CALL_OF_SPECIFICATION(builder):
    return (
        "record",
        [("dependency", "wrapper"), ("parameters", ("tuple", "type", eval_type(builder))), ("return_type", "type")],
    )


def function_builder(builder, out):
    """Functions whose borrows have lifetimes, as Rust's `fn f<'a, 'b, 'c>(x: &'a T, y: &'b U) -> &'c V where
    'a: 'c, 'b: 'c`, built from three const functions a function builder (a target kit's) composes:
    `lifetimes.input({level, type})` is the borrow type `type` as an input of the function at `level` (each
    parameter its own, in order), `lifetimes.output({level, type})` the same as its output (at the level after the
    inputs); either yields `type` itself when it is not a borrow type. The function is defined with those types (the
    target's `function_dependency`), and `lifetimes.call_of({dependency, parameters, return_type})` is the callable over
    it (`dependency` the function's lowering wrapper, as the target's `function_dependency` yields it; `parameters`,
    `return_type` its parameter and result types as made above): a constant callable (its lowering wrapper; the function
    in a body). All three serve dynamic arguments too (a dependency is a host value), as the targets' factories do.
    Levels need no set to qualify them: a level never leaves the body of its function, so every level in a body is that
    function's own.

    In the body, a parameter's references carry its level, as does everything reached from them (fields, elements,
    `match`, reborrows); converting to the output checks the level (`_borrow_type_implementation`'s cast): the result
    can only be reached from a borrowed parameter (a local's borrow carries none), never with a stronger kind. At a
    call, the arguments convert to the inputs without taking a level, and the result is a declared borrow whose loans
    are the borrowed arguments' roots and paths, each registered at the call as a borrow of its root: while the result
    lives (bound, moved on, or carried out of a block as a value) those roots stay borrowed as the loan's kind
    (dropping, moving or reassigning them, or borrowing them against that kind, is refused), until it is dropped or
    consumed as a plain value. A result of a type
    holding loans (`loans_interface`: an owned type, destructor.atz) holds the same loans, each as its parameter's kind:
    a pending operation on its arguments keeps them borrowed until it is dropped; such a value only converts to a type
    holding its loans, so it never outlives the caller's bindings by being passed or returned as a plain owned value.
    Inside a body with levels, the result also carries the latest level its borrowed arguments carry (none when one
    carries none), so a function can return what a call over its parameters returns."""
    define_interface(
        builder, out, "borrowing_function_interface", entry("dependency", builder.module_builder.eval_value())
    )
    define_object(
        builder,
        out,
        "borrowing_function",
        "lifetime function",
        builder.record(
            entry("dependency", builder.module_builder.eval_value()),
            entry("parameters", builder.list_type(eval_type(builder))),
            entry("return_type", eval_type(builder)),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("borrowing_function"),
            object_type(builder, "borrowing_function_interface"),
            entry("dependency", inner_field(builder, "dependency")),
        )
    )
    self_type(
        builder,
        out,
        "borrowing_function",
        builder.string("lifetime function"),
        builder.aspect_dispatch(aspect_id(builder, "function")),
        builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
        builder.module_builder.panic(builder.string("cast_from unreachable")),
        builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                has_aspect(builder, xx(builder), argument(builder, "other"), "borrowing_function_interface")
            ),
        ),
    )
    eresult_type = builder.call(builder.module_builder.types_eresult(), code_value_type(builder))

    def is_input(type_):
        return and_bool(
            builder,
            is_borrow_type(builder, type_),
            and_bool(
                builder,
                builder.field(borrow_field(builder, type_, "level"), "is_some"),
                builder.not_(is_output(builder, borrow_field(builder, type_, "level"))),
            ),
        )

    out.append(
        builder.implement_interface(
            builder.use("borrowing_function"),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    # the arguments: the one argument itself for one parameter, else the tuple's parts
                    builder.let("count", builder.field(inner_field(builder, "parameters"), "len")),
                    builder.let("argument_values", builder.list_new(code_value_type(builder))),
                    builder.if_else(
                        builder.equal(builder.use("count"), builder.int_of(1)),
                        builder.push(builder.use("argument_values"), argument(builder, "argument")),
                        builder.sequence(
                            builder.let(
                                "tuple_parts",
                                target_builder.tuple_parts(
                                    builder, xx(builder), loc(builder), argument(builder, "argument")
                                ),
                            ),
                            builder.if_only(
                                builder.not_(builder.field(builder.use("tuple_parts"), "is_some")),
                                return_method(
                                    builder,
                                    error_code_value(
                                        builder, loc(builder), "lifetime function: the argument must be a tuple"
                                    ),
                                ),
                            ),
                            builder.foreach(
                                builder.field(builder.use("tuple_parts"), "value"),
                                "er",
                                builder.push(
                                    builder.use("argument_values"), unwrap_code_value_method(builder, builder.use("er"))
                                ),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(
                            builder.equal(builder.field(builder.use("argument_values"), "len"), builder.use("count"))
                        ),
                        return_method(
                            builder,
                            error_code_value(
                                builder, loc(builder), "lifetime function: the call has the wrong number of arguments"
                            ),
                        ),
                    ),
                    # each converted to its parameter type; a borrowed one's provenance is a loan of the result (the
                    # loans to register: root, path and kind)
                    builder.let("loans", builder.list_new(_loan_specification_type(builder))),
                    # the latest level the borrowed arguments carry (a result lives no longer than the shortest of
                    # them); none when one carries none
                    builder.let(
                        "result_level",
                        builder.record(
                            entry("value", builder.int_of(0)),
                            entry("any", builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
                            entry("ok", builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
                        ),
                    ),
                    builder.let("fields", builder.map_new(builder.module_builder.types_constkey(), eresult_type)),
                    builder.let("index", builder.record(entry("value", builder.int_of(0)))),
                    # each converted argument borrow is held for the call (target_builder's `fn_call_impl` alike): all
                    # of the call's argument borrows coexist, so overlapping ones (a mutable one and any other of a
                    # related path) are refused; the holds end once the call has its arguments
                    target_builder.argument_holds_let(builder),
                    builder.foreach(
                        inner_field(builder, "parameters"),
                        "parameter_type",
                        builder.sequence(
                            builder.let(
                                "argument_code_value",
                                unwrap_code_value_method(
                                    builder,
                                    cast_value(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        builder.use("parameter_type"),
                                        builder.call_method(
                                            builder.use("argument_values"),
                                            "get",
                                            builder.field(builder.use("index"), "value"),
                                        ),
                                    ),
                                ),
                            ),
                            *target_builder.argument_hold_statements(
                                builder,
                                "argument_code_value",
                                lambda errors: return_method(
                                    builder, builder.eresult_errors(code_value_type(builder), errors)
                                ),
                            ),
                            builder.let("at", code_value_value_type(builder, builder.use("argument_code_value"))),
                            # a borrowed argument: its own provenance is a loan (as the parameter's kind), and the
                            # loans it holds (another call's result passed on) stay the result's (registered anew
                            # below: the argument's own end as the call consumes it)
                            builder.if_only(
                                and_bool(
                                    builder,
                                    is_input(builder.use("parameter_type")),
                                    is_borrow_type(builder, builder.use("at")),
                                ),
                                builder.sequence(
                                    builder.if_only(
                                        has_origin(builder, borrow_field(builder, builder.use("at"), "origin")),
                                        builder.push(
                                            builder.use("loans"),
                                            builder.record(
                                                entry(
                                                    "root",
                                                    origin_root(
                                                        builder, borrow_field(builder, builder.use("at"), "origin")
                                                    ),
                                                ),
                                                entry("path", borrow_field(builder, builder.use("at"), "path")),
                                                entry(
                                                    "kind",
                                                    borrow_field(builder, builder.use("parameter_type"), "kind"),
                                                ),
                                                entry(
                                                    "via",
                                                    origin_via(
                                                        builder, borrow_field(builder, builder.use("at"), "origin")
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                    builder.foreach(
                                        borrow_field(builder, builder.use("at"), "loans"),
                                        "__loan",
                                        builder.push(
                                            builder.use("loans"),
                                            builder.record(
                                                entry("root", builder.field(builder.use("__loan"), "root")),
                                                entry("path", builder.field(builder.use("__loan"), "path")),
                                                entry("kind", builder.field(builder.use("__loan"), "kind")),
                                                entry("via", builder.field(builder.use("__loan"), "via")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            builder.if_only(
                                is_input(builder.use("parameter_type")),
                                builder.sequence(
                                    builder.let(
                                        "cl",
                                        builder.if_else(
                                            is_borrow_type(builder, builder.use("at")),
                                            carried_level(
                                                builder,
                                                borrow_field(builder, builder.use("at"), "origin"),
                                                borrow_field(builder, builder.use("at"), "level"),
                                            ),
                                            builder.option_none(int_type(builder)),
                                        ),
                                    ),
                                    builder.if_else(
                                        builder.field(builder.use("cl"), "is_some"),
                                        builder.sequence(
                                            builder.module_builder.set(
                                                builder.field(builder.use("result_level"), "any"),
                                                builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
                                            ),
                                            builder.if_only(
                                                builder.module_builder.operator_gt(
                                                    builder.field(builder.use("cl"), "value"),
                                                    builder.field(builder.use("result_level"), "value"),
                                                ),
                                                builder.module_builder.set(
                                                    builder.field(builder.use("result_level"), "value"),
                                                    builder.field(builder.use("cl"), "value"),
                                                ),
                                            ),
                                        ),
                                        builder.module_builder.set(
                                            builder.field(builder.use("result_level"), "ok"),
                                            builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
                                        ),
                                    ),
                                ),
                            ),
                            builder.call_method(
                                builder.use("fields"),
                                "put",
                                builder.tuple(
                                    target_builder.index_key(builder, builder.field(builder.use("index"), "value")),
                                    ok_code_value(builder, builder.use("argument_code_value")),
                                ),
                            ),
                            builder.increment(builder.field(builder.use("index"), "value")),
                        ),
                    ),
                    target_builder.argument_holds_release(builder),
                    # no `loans_end` over the arguments here (unlike `fn_call_impl`): a borrow argument's loans stay
                    # the result's, carried into the converted type (`release_to` keeps them: the parameter is an
                    # input, not an output) and registered anew below with the result's own ids
                    builder.let(
                        "call_argument",
                        builder.if_else(
                            builder.equal(builder.use("count"), builder.int_of(1)),
                            unwrap_code_value_method(
                                builder,
                                builder.call_method(
                                    builder.use("fields"), "get", target_builder.index_key(builder, builder.int_of(0))
                                ),
                            ),
                            interface_call(
                                builder,
                                builder.module_builder.eval_target(),
                                "record",
                                builder.field(xx(builder), "target"),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("code", code_none(builder, loc(builder))),
                                    entry("fields", builder.use("fields")),
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "result",
                        unwrap_code_value_method(
                            builder,
                            target_builder.const_eval_in(
                                builder,
                                xx(builder),
                                loc(builder),
                                builder.stage(
                                    builder.call(
                                        builder.lower(inner_field(builder, "dependency")),
                                        builder.module_builder.graft(builder.use("call_argument")),
                                    )
                                ),
                            ),
                        ),
                    ),
                    # the result's loans, each a borrow registered now (checked: a conflicting live borrow is an
                    # error), its id in the loan: the result ends them where it ends
                    builder.let("result_loans", builder.list_new(loan_type(builder))),
                    builder.if_only(
                        or_bool(
                            builder,
                            has_aspect(builder, xx(builder), inner_field(builder, "return_type"), "loans_interface"),
                            and_bool(
                                builder,
                                is_borrow_type(builder, inner_field(builder, "return_type")),
                                is_output(builder, borrow_field(builder, inner_field(builder, "return_type"), "level")),
                            ),
                        ),
                        builder.sequence(
                            builder.foreach(
                                builder.use("loans"),
                                "__new_loan",
                                builder.sequence(
                                    builder.let(
                                        "lid", builder.call_method(tracker(builder), "next_id", builder.tuple())
                                    ),
                                    builder.let(
                                        "__new_loan_borrow",
                                        unwrap_method(
                                            builder,
                                            builder.call_method(
                                                tracker(builder),
                                                "borrow",
                                                builder.record(
                                                    entry("xx", xx(builder)),
                                                    entry("loc", loc(builder)),
                                                    entry("root", builder.field(builder.use("__new_loan"), "root")),
                                                    entry("path", builder.field(builder.use("__new_loan"), "path")),
                                                    entry("kind", builder.field(builder.use("__new_loan"), "kind")),
                                                    entry("id", builder.use("lid")),
                                                    entry("via", builder.field(builder.use("__new_loan"), "via")),
                                                ),
                                            ),
                                            code_value_type(builder),
                                        ),
                                    ),
                                    builder.push(
                                        builder.use("result_loans"),
                                        builder.record(
                                            entry("root", builder.field(builder.use("__new_loan"), "root")),
                                            entry("path", builder.field(builder.use("__new_loan"), "path")),
                                            entry("kind", builder.field(builder.use("__new_loan"), "kind")),
                                            entry("id", builder.use("lid")),
                                            entry("via", builder.field(builder.use("__new_loan"), "via")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    # a result of a type holding loans holds the borrowed arguments'
                    builder.if_only(
                        has_aspect(builder, xx(builder), inner_field(builder, "return_type"), "loans_interface"),
                        return_method(
                            builder,
                            ok_code_value(
                                builder,
                                retag_in_method(
                                    builder,
                                    builder.use("result"),
                                    interface_call(
                                        builder,
                                        lowered_object_type(builder, "loans_interface"),
                                        "with_loans",
                                        builder.field(
                                            aspect_lookup(
                                                builder,
                                                xx(builder),
                                                inner_field(builder, "return_type"),
                                                lowered_object_type(builder, "loans_interface"),
                                            ),
                                            "value",
                                        ),
                                        builder.use("result_loans"),
                                    ),
                                    code_value_type(builder),
                                ),
                            ),
                        ),
                    ),
                    # an output result is a declared borrow holding the loans (no origin: a root of its own)
                    builder.if_only(
                        builder.not_(
                            and_bool(
                                builder,
                                is_borrow_type(builder, inner_field(builder, "return_type")),
                                is_output(builder, borrow_field(builder, inner_field(builder, "return_type"), "level")),
                            )
                        ),
                        return_method(builder, ok_code_value(builder, builder.use("result"))),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            retag_in_method(
                                builder,
                                builder.use("result"),
                                borrow_type(
                                    builder,
                                    borrow_field(builder, inner_field(builder, "return_type"), "kind"),
                                    borrow_field(builder, inner_field(builder, "return_type"), "under"),
                                    borrow_field(builder, inner_field(builder, "return_type"), "owned"),
                                    builder.boolean(True),
                                    no_origin(builder),
                                    empty_path(builder),
                                    builder.option_none(int_type(builder)),
                                    level=builder.if_else(
                                        and_bool(
                                            builder,
                                            builder.field(builder.use("result_level"), "any"),
                                            builder.field(builder.use("result_level"), "ok"),
                                        ),
                                        builder.option_some(
                                            input_output_level_type(builder),
                                            builder.record(
                                                entry("level", builder.field(builder.use("result_level"), "value")),
                                                entry(
                                                    "output",
                                                    builder.module_builder.as_(
                                                        builder.boolean(False), bool_type(builder)
                                                    ),
                                                ),
                                            ),
                                        ),
                                        builder.option_none(input_output_level_type(builder)),
                                    ),
                                    loans=builder.use("result_loans"),
                                ),
                                code_value_type(builder),
                            ),
                        )
                    ),
                ),
            ),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )

    def lowered(value):
        """The const function's result: the host value `value` lowered into the caller's stage."""
        return builder.return_(
            ok_code_value(
                builder,
                unwrap_code_value_method(
                    builder,
                    target_builder.const_eval_in(
                        builder, xx(builder), loc(builder), builder.stage(builder.lower(value))
                    ),
                ),
            )
        )

    for name, output in [("input", False), ("output", True)]:
        label = "lifetimes." + name
        target_builder.const_function(
            builder,
            out,
            name + "_definition",
            label,
            body(
                builder,
                *target_builder.const_argument(
                    builder,
                    label,
                    argument(builder, "argument"),
                    LEVELED_SPECIFICATION,
                    "__argument",
                ),
                builder.let("argument_type", builder.field(builder.use("__argument"), "type")),
                builder.if_only(
                    builder.not_(is_borrow_type(builder, builder.use("argument_type"))),
                    lowered(builder.use("argument_type")),
                ),
                builder.let(
                    "leveled_type",
                    borrow_type(
                        builder,
                        borrow_field(builder, builder.use("argument_type"), "kind"),
                        borrow_field(builder, builder.use("argument_type"), "under"),
                        borrow_field(builder, builder.use("argument_type"), "owned"),
                        builder.boolean(True),
                        no_origin(builder),
                        empty_path(builder),
                        builder.option_none(int_type(builder)),
                        level=builder.option_some(
                            input_output_level_type(builder),
                            builder.record(
                                entry("level", builder.field(builder.use("__argument"), "level")),
                                entry(
                                    "output", builder.module_builder.as_(builder.boolean(output), bool_type(builder))
                                ),
                            ),
                        ),
                    ),
                ),
                lowered(builder.use("leveled_type")),
            ),
            result="type",
            argument_spec=LEVELED_SPECIFICATION,
        )
    target_builder.const_function(
        builder,
        out,
        "call_of_definition",
        "lifetimes.call_of",
        body(
            builder,
            *target_builder.const_argument(
                builder,
                "lifetimes.call_of",
                argument(builder, "argument"),
                CALL_OF_SPECIFICATION(builder),
                "__argument",
            ),
            builder.let(
                "function_wrapper",
                target_builder.lower_wrapper(
                    builder,
                    construct(
                        builder,
                        "borrowing_function",
                        entry("dependency", builder.field(builder.use("__argument"), "dependency")),
                        entry("parameters", builder.field(builder.use("__argument"), "parameters")),
                        entry("return_type", builder.field(builder.use("__argument"), "return_type")),
                    ),
                ),
            ),
            lowered(builder.use("function_wrapper")),
        ),
        result="wrapper",
        argument_spec=CALL_OF_SPECIFICATION(builder),
    )
