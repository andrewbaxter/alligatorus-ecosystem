"""jiff-core-<area>.atz: the logic of the jiff port, belonging to no target, a module per area (`file_of`).

Every export is a const function, one per function of the spec (spec.py) but the kit functions (whose bodies the
kits write), named as the function (a function with a body per i128 representation has one per representation,
`<name>__<repr>`): called from inside a target function body with a record of ops (values of the caller's target),
it stages the function's body
in the caller's context. The ops (`operations(f)`):

    type_<prim>                 the target's type for each abstract prim (i8 i16 i32 i64 bool) and kit type (text
                                sink)
    struct_<struct>             each struct's type: a record literal cast to it constructs one
    enum_<enum>                 each enum: `{type, <variant>...}`, a constructor per variant (taking `()`)
    option_constructors_<ty>    each option (`spec.option`): the target's option of `ty`, with the constructors
                                `some(v)` and `none(())`; read with `match` on `some` and `none`
    option_type_<ty>            each option's type
    list_type_<ty>              each list (`spec.list_`, dynamic-only areas): the list type of `ty` (`new`, `push`,
                                `len`, `get`, `set`: Context's `list_*`)
    error                       the error union: `{type, <variant>...}`, a constructor per variant (one without a
                                payload takes `()`)
    result_<ty>                 each result union: `{type, ok, err}`
    function_<callee>           each function the body calls (a fallible one returns its result union)
    reference_type_<ty>         the type of a borrow of `ty`, for each borrowed parameter's
    text_<hex>                  each text constant the body uses (`Context.text_constant`: its UTF-8 bytes in hex),
                                the kit's `text` of it
    <param>                     the function's parameters

No prefix starts another (`error` is a whole name), no parameter starts with one (`OPERATION_PREFIXES`), and no
struct, enum, option or list name makes two op names equal. The core module binds each op `<op>` as `operation_<op>`
(json.ops_module).

The staged code is an expression whose value is the function's: a block (labeled `function`) ending every path with a
return of the function's value: a fallible function's is its result union (`ok` with the value; `err` with an error,
which a call of a fallible function also returns as soon as the callee yields one). An owned parameter (one owning
something, spec.owns, not borrowed) is moved into a local of the block first (`Context.parameter_lets`), so each path
leaving the block moves or drops it there: the parameter itself lives past the block, where paths moving it in some
branches and not others would join. Only the matrix's standard forms are used, so the staged code works on every
target."""

from ..json.json import ops_module
from ..target_builder import graft, integer_constant
from ..source_builder import SourceBuilder
from . import spec


def file_of(area):
    """The core module of the area `area` (spec.AREAS): its functions' const functions (a module per area: one
    definition set holding every function's would outgrow a generated class's source location table)."""
    return "jiff_core_" + area + ".atz"


# The label of a body's block: a body's value is the function's, and a return leaves it.
FUNCTION_LABEL = "function"


# The prefixes of the ops' names but the parameters' (see the module docstring), and the error union's whole name.
OPERATION_PREFIXES = [
    "type_",
    "struct_",
    "enum_",
    "option_constructors_",
    "option_type_",
    "list_type_",
    "result_",
    "function_",
    "reference_type_",
    "text_",
]
ERROR_OPERATION = "error"


def _all_operations(function):
    for name, _ in function.parameters:
        assert name != ERROR_OPERATION and not name.startswith(tuple(OPERATION_PREFIXES)), (function.name, name)
    return (
        ["type_" + primitive for primitive in spec.PRIMITIVES + spec.KIT_TYPES]
        + ["struct_" + struct.name for struct in spec.STRUCTS]
        + ["enum_" + enum.name for enum in spec.ENUMS]
        + ["option_constructors_" + type_ for type_ in spec.OPTIONS]
        + ["option_type_" + type_ for type_ in spec.OPTIONS]
        + ["list_type_" + type_ for type_ in spec.LISTS]
        + [ERROR_OPERATION]
        + [spec.result_name(type_) for type_ in spec.results()]
        + ["function_" + callee for callee in function.calls]
        + ["reference_type_" + spec.ref_inner(type_) for _, type_ in function.parameters if spec.is_ref(type_)]
        + [name for name, _ in function.parameters]
    )


_OPERATIONS = {}

# The prefix of a text constant's op (`Context.text_constant`): `text_` and the text's UTF-8 bytes in hex.
TEXT_OPERATION_PREFIX = "text_"


def text_operation(value):
    return TEXT_OPERATION_PREFIX + value.encode().hex()


def is_text_operation(name):
    return name.startswith(TEXT_OPERATION_PREFIX)


def text_of_operation(name):
    """The text constant of the op `name` (`text_op`)."""
    assert is_text_operation(name), name
    return bytes.fromhex(name[len(TEXT_OPERATION_PREFIX) :]).decode()


# The expression variants reading a value (`Context.owned_value`)
_READS = {"scope_use", "graft", "field"}


def _parameter_local(param):
    """The local a body reads the parameter `param` through (Context.parameter_lets)."""
    return "__owned_" + param


def _text_local(op):
    """The local a body binds the text constant of the op `op` to (Context.text_lets)."""
    return "__" + op


def text_operations():
    """The ops of every text constant any function's body uses (a kit makes each once where it needs to)."""
    out = set()
    for name, function, representation, _ in exports():
        out.update(name for name in operations(function, representation) if is_text_operation(name))
    return sorted(out)


def export_name(function, representation):
    """The name of the const function staging `f`'s body for the i128 representation `repr` (spec.REPRESENTATIONS): the
    function's own name, or `<name>__<repr>` for one with a body per representation."""
    return function.name + "__" + representation if isinstance(function.generator, dict) else function.name


def operations(function, representation):
    """The ops of `f`'s const function for the representation `repr`, in order: those its body uses (found by
    generating the body once, in a builder of its own, recording the ops it reads), so a call passes and unpacks
    only those."""
    key = export_name(function, representation)
    if key not in _OPERATIONS:
        used = {}
        for each in spec.generators_of(function):
            context = Context(SourceBuilder("jiff", None), function)
            spec.generators_of(function)[each](context)
            context.parameter_lets()
            used[each] = context.used
        # a call one representation's body makes is declared (`f.calls`) for the function
        unused = {"function_" + callee for callee in function.calls} - set().union(*used.values())
        assert not unused, (function.name, "declares calls it doesn't make", sorted(unused))
        for each, each_used in used.items():
            _OPERATIONS[export_name(function, each)] = [
                name for name in _all_operations(function) if name in each_used
            ] + sorted(name for name in each_used if is_text_operation(name))
    return _OPERATIONS[key]


def exports():
    """(export name, f, repr, gen) of every const function: one per function, or one per representation of a
    function with a body per representation."""
    out = []
    for function in spec.FUNCTIONS:
        if spec.is_kit_function(function):
            continue
        if isinstance(function.generator, dict):
            out.extend(
                (export_name(function, representation), function, representation, function.generator[representation])
                for representation in spec.REPRESENTATIONS
            )
        else:
            out.append((function.name, function, spec.REPRESENTATIONS[0], function.generator))
    return out


class Context:
    """What a body generator writes with: the function `f`'s ops and the matrix's standard forms. Every value is an
    expression of the staged code."""

    def __init__(self, builder, function):
        self.builder = builder
        self.module_builder = builder.module_builder
        self.function = function
        self._count = 0
        # the ops the body has read
        self.used = set()
        # the parameters read through locals (`parameter_lets`: the owned ones, moved; the borrowed ones and the sink,
        # rebound), and those the body has read
        self.rebound = [
            name for name, type_ in function.parameters if spec.owns(type_) or spec.is_ref(type_) or type_ == "sink"
        ]
        self.rebound_read = set()

    def fresh(self, prefix):
        self._count += 1
        return "__" + prefix + "_" + str(self._count)

    def operation(self, name):
        self.used.add(name)
        return graft(self.builder, self.builder.use("operation_" + name))

    # --- types and values ---

    def type_(self, type_):
        """The target type of the type reference `ty`."""
        if spec.is_option(type_):
            return self.operation("option_type_" + spec.option_inner(type_))
        if spec.is_enum(type_):
            return self.builder.field(self.operation("enum_" + type_), "type")
        if spec.is_ref(type_):
            return self.operation("reference_type_" + spec.ref_inner(type_))
        return self.operation(("type_" if spec.is_primitive(type_) or spec.is_kit_type(type_) else "struct_") + type_)

    def enum(self, name, variant, payload=None):
        """The enum `name`'s value `variant` (carrying `payload` when the variant has one)."""
        enum = spec.enum_named(name)
        assert variant in enum.variants, (name, variant)
        assert (payload is None) == (enum.payloads[variant] is None), (name, variant)
        op = self.operation("enum_" + name)
        made = self.builder.call(self.builder.field(op, variant), self.builder.tuple() if payload is None else payload)
        return self.module_builder.as_(made, self.builder.field(self.operation("enum_" + name), "type"))

    def some(self, type_, value):
        """The option `ty` (`spec.option`'s reference) holding `value`."""
        return self.builder.call(
            self.builder.field(self.operation("option_constructors_" + spec.option_inner(type_)), "some"), value
        )

    def none(self, type_):
        """The empty option `ty`."""
        return self.builder.call(
            self.builder.field(self.operation("option_constructors_" + spec.option_inner(type_)), "none"),
            self.builder.tuple(),
        )

    # --- lists (dynamic-only areas: spec.list_) ---

    def _list_operation(self, type_):
        assert spec.kits_of_area(spec.area_of(self.function)) == spec.DYNAMIC_ONLY, (
            self.function.name,
            "a list outside dynamic",
        )
        return self.operation("list_type_" + type_)

    def list_new(self, type_):
        """An empty list of `ty` (a fresh one each evaluation)."""
        return self.builder.call_method(self._list_operation(type_), "new", self.builder.tuple())

    def list_push(self, items, value):
        """The statement appending `value` to the list `xs` (a reference: every holder sees it)."""
        return self.builder.push(items, value)

    def list_length(self, items):
        """The length of the list `xs` as an i64."""
        return self.wrap(self.builder.field(items, "len"), "i64")

    def list_get(self, items, index):
        """The element `i` (an int, within the list) of the list `xs`."""
        return self.builder.call_method(items, "get", self.wrap(index, "i32"))

    def list_set(self, items, index, value):
        """The statement replacing the element `i` (within the list) of `xs` with `value`."""
        return self.builder.call_method(items, "set", self.builder.tuple(self.wrap(index, "i32"), value))

    def match(self, value, arms, bind=None):
        """`match value`: `arms` is (variant, expression) pairs, every variant's; `bind` names the payload."""
        return self.builder.match_of(
            value,
            bind or self.fresh("payload"),
            None,
            *[self.builder.entry(variant, expression) for variant, expression in arms]
        )

    def constant(self, value, primitive):
        """The constant `value` as the prim `prim` (a bool constant for "bool")."""
        if primitive == "bool":
            return self.module_builder.as_(self.builder.boolean(value), self.type_("bool"))
        if primitive == "f64":
            return self.module_builder.as_(self.builder.number(value), self.type_("f64"))
        return integer_constant(self.builder, value, lambda: self.type_(primitive))

    def constant_i8(self, value):
        return self.constant(value, "i8")

    def constant_i16(self, value):
        return self.constant(value, "i16")

    def constant_i32(self, value):
        return self.constant(value, "i32")

    def constant_i64(self, value):
        return self.constant(value, "i64")

    def text_constant(self, value):
        """The text constant `value` (a str: jiff's static strings, `"UTC"`), as the kit's `text`: the local the
        body binds it to once (`text_lets`; a kit's text is code making it, which can't be placed twice)."""
        name = text_operation(value)
        self.used.add(name)
        return self.builder.use(_text_local(name))

    def text_lets(self):
        """The bindings of the text constants the body uses, each its op's value once (before the body)."""
        return [
            self.builder.let(_text_local(name), graft(self.builder, self.builder.use("operation_" + name)))
            for name in sorted(self.used)
            if is_text_operation(name)
        ]

    def parameter_lets(self):
        """The bindings of the read parameters' locals (before the body), each its parameter cast to its type: an
        owned one is moved into its local; a borrowed one (`ref_`) or the sink is rebound as a borrow of its declared
        type. The op of a parameter is one reference value, read where the body was staged: used as it is in several
        arms it would be consumed (its reservation ended) only on the paths that use it and stay reserved on the
        others (an arm leaving the function), so the owner's drop at the body end would refuse; a binding ends its
        borrow on every path and each use of it is a fresh reservation, consumed where it is used."""
        types = dict(self.function.parameters)
        return [
            self.builder.let(
                _parameter_local(name), self.module_builder.as_(self.operation(name), self.type_(types[name]))
            )
            for name in self.rebound
            if name in self.rebound_read
        ]

    def parameter(self, name):
        """The parameter `name` (a rebound one's local, `parameter_lets`)."""
        assert name in [name for name, _ in self.function.parameters], (self.function.name, name)
        if name in self.rebound:
            self.rebound_read.add(name)
            return self.builder.use(_parameter_local(name))
        return self.operation(name)

    def use(self, name):
        return self.builder.use(name)

    def let(self, name, value):
        return self.builder.let(name, value)

    def set(self, place, value):
        return self.module_builder.set(place, value)

    def sequence(self, *statements):
        return self.builder.sequence(*statements)

    def new(self, struct, **fields):
        """A value of the struct `struct` from its fields."""
        declaration = spec.struct_named(struct)
        assert sorted(fields) == sorted(name for name, _ in declaration.fields), (struct, sorted(fields))
        return self.module_builder.as_(
            self.builder.record(*[self.builder.entry(name, fields[name]) for name, _ in declaration.fields]),
            self.type_(struct),
        )

    def get(self, value, *fields):
        return self.builder.field(value, *fields)

    def wrap(self, value, primitive):
        """`value` (an int) as the int prim `prim`, wrapping (identity where the target has one int type)."""
        return self.builder.call_method(value, "wrap", self.type_(primitive))

    def to_float(self, value, primitive="f64"):
        """`value` (an int) as the float prim `prim`, rounded to the nearest (Rust's `as f64`)."""
        return self.builder.call_method(value, "to_float", self.type_(primitive))

    def truncate(self, value, primitive):
        """The f64 `value` truncated toward zero as the int prim `prim`. The truncated value must fit `prim` (the
        targets differ outside it: Rust's saturating `as` is written as range checks before the conversion)."""
        return self.builder.call_method(value, "trunc", self.type_(primitive))

    # --- operators ---

    def add(self, left, right):
        return self.module_builder.operator_add(left, right)

    def subtract(self, left, right):
        return self.module_builder.operator_sub(left, right)

    def multiply(self, left, right):
        return self.module_builder.operator_mul(left, right)

    def divide(self, left, right):
        """Integer division truncating toward zero (Rust's `/`)."""
        return self.module_builder.operator_div(left, right)

    def remainder(self, left, right):
        """The remainder of truncating division (Rust's `%`)."""
        return self.module_builder.operator_mod(left, right)

    def negate(self, left):
        return self.module_builder.operator_neg(left)

    def equal(self, left, right):
        return self.builder.equal(left, right)

    def not_equal(self, left, right):
        return self.module_builder.operator_ne(left, right)

    def less(self, left, right):
        return self.module_builder.operator_lt(left, right)

    def less_or_equal(self, left, right):
        return self.module_builder.operator_le(left, right)

    def greater(self, left, right):
        return self.module_builder.operator_gt(left, right)

    def greater_or_equal(self, left, right):
        return self.module_builder.operator_ge(left, right)

    def and_(self, left, right):
        return self.module_builder.operator_and(left, right)

    def or_(self, left, right):
        return self.module_builder.operator_or(left, right)

    def not_(self, left):
        return self.builder.not_(left)

    def xor(self, left, right):
        return self.module_builder.operator_xor(left, right)

    def shift_right(self, left, right):
        return self.module_builder.operator_shr(left, right)

    def shift_left(self, left, right):
        return self.module_builder.operator_shl(left, right)

    # --- control ---

    def if_(self, condition, then, else_=None):
        if else_ is None:
            return self.builder.if_only(condition, then)
        return self.builder.if_else(condition, then, else_)

    def loop(self, label, *statements):
        return self.module_builder.labeled(label, self.module_builder.loop(self.builder.sequence(*statements)))

    def break_(self, label):
        return self.module_builder.return_label(label)

    def block(self, label, *statements):
        """A labeled block whose statements yield its value with `yield_(label, value)`."""
        return self.module_builder.labeled(label, self.builder.sequence(*statements))

    def yield_(self, label, value):
        return self.module_builder.return_to(label, value)

    # --- functions ---

    def call(self, name, *arguments):
        """A call of the function `name` (one of `f.calls`): a fallible one's error is returned at once, its value
        is the call's."""
        assert name in self.function.calls, (self.function.name, name)
        callee = spec.function_named(name)
        assert len(arguments) == len(callee.parameters), (name, len(arguments))
        call = self.builder.call(
            self.operation("function_" + name), arguments[0] if len(arguments) == 1 else self.builder.tuple(*arguments)
        )
        if not callee.fallible:
            return call
        assert self.function.fallible, (self.function.name, "calls the fallible", name)
        result = self.fresh("result")
        return self.builder.match_of(
            call,
            result,
            None,
            self.builder.entry("ok", self.owned_value(self.builder.use(result), callee.return_type)),
            self.builder.entry("err", self._leave(self._result("err", self.builder.use(result)))),
        )

    def call_result(self, name, *arguments):
        """The call of the fallible function `name` (one of `f.calls`) as its result union, unmatched (`call` returns an
        error at once; this lets the caller handle it)."""
        assert name in self.function.calls and spec.function_named(name).fallible, (self.function.name, name)
        return self.builder.call(
            self.operation("function_" + name), arguments[0] if len(arguments) == 1 else self.builder.tuple(*arguments)
        )

    def _result(self, variant, value):
        name = spec.result_name(self.function.return_type)
        return self.module_builder.as_(
            self.builder.call(self.builder.field(self.operation(name), variant), value),
            self.builder.field(self.operation(name), "type"),
        )

    def _leave(self, value):
        """Leaves the body (the block labeled `function`) with the function's value `value`."""
        return self.module_builder.return_to(FUNCTION_LABEL, value)

    def return_(self, value):
        """Returns the function's value (`ok` of it for a fallible function), cast when it owns something (the
        block's type is its first return's: `owned_value`)."""
        if self.function.fallible:
            return self._leave(self._result("ok", value))
        return self._leave(self.owned_value(value, self.function.return_type))

    def owned_value(self, value, type_):
        """`value` (of the type reference `ty`) cast to its type when it owns something and is a read (of a binding,
        a payload's, a parameter or a field): such a read is a reference to it, and a block's, match's or if's type is
        its first arm's. A made value (a call's, a constructor's) is its type already."""
        if spec.owns(type_) and next(iter(value["variant"])) in _READS:
            return self.module_builder.as_(value, self.type_(type_))
        return value

    def error(self, variant, payload=None):
        """An error value of the variant `variant`."""
        declaration = spec.error_named(variant)
        assert (payload is None) == (declaration.payload is None), variant
        made = self.builder.call(
            self.builder.field(self.operation(ERROR_OPERATION), variant),
            self.builder.tuple() if payload is None else payload,
        )
        return self.module_builder.as_(made, self.builder.field(self.operation(ERROR_OPERATION), "type"))

    def fail(self, variant, payload=None):
        """Returns the error of the variant `variant` (the function is fallible)."""
        assert self.function.fallible, self.function.name
        return self._leave(self._result("err", self.error(variant, payload)))

    def fail_bounds(self, bound):
        return self.fail("bounds", self.enum(spec.BOUND_ENUM, bound))

    def in_bounds(self, value, bound):
        """`value()` (a thunk making an expression without effects, an i64) lies within the bound `bound`."""
        limits = spec.BOUND[bound]
        return self.and_(
            self.greater_or_equal(value(), self.constant(limits.min, "i64")),
            self.less_or_equal(value(), self.constant(limits.max, "i64")),
        )

    def check(self, name, bound):
        """Fails with the bound `bound` unless the i64 local `name` lies within it."""
        return self.if_(self.not_(self.in_bounds(lambda: self.use(name), bound)), self.fail_bounds(bound))


def module(builder, area):
    def code(function, generator):
        def made():
            context = Context(builder, function)
            body = generator(context)
            lets = context.parameter_lets() + context.text_lets()
            return builder.module_builder.labeled(FUNCTION_LABEL, builder.sequence(*lets, body) if lets else body)

        return made

    entries = [
        (name, operations(function, representation), code(function, generator))
        for name, function, representation, generator in exports()
        if spec.area_of(function) == area
    ]
    return ops_module(builder, "jiff_" + area, entries)
