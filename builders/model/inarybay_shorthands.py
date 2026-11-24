"""Shorthands shared by the inarybay builders (inarybay.py, inarybay_plan.py, inarybay_dynamic.py): bodies of the
definition set's functions reach module bindings lowered, and these helpers lower them.

`Library(builder, qualifier, panic_prefix)` wraps a builder for a module whose set is bound as `definer` and whose
records are bound as `<name>_record`, unions as `<name>_union` (their types as `<name>_union_type`) with variant
constructors `<name>_variant_<tag>`, functions as `<name>_definition` (declared) / `<name>`.
"""

from ..source_builder import entry
from ..target_builder import _body_statements, set_function


class Library:
    def __init__(self, builder, qualifier, panic_prefix):
        self.builder = builder
        self.qualifier = qualifier
        self.panic_prefix = panic_prefix
        # declared record type expressions made by `record_type`, by identity: a function taking one is given its
        # argument cast to it (an argument of a record type is an argument record, which cannot be bound or stored)
        self._record_types = {}

    # --- module level ---

    def record(self, top, name):
        builder = self.builder
        top.append(
            builder.let(
                name + "_record",
                builder.call_method(builder.use("definer"), "record", builder.string(self.qualifier + " " + name)),
            )
        )

    def implement(self, top, name, *fields):
        builder = self.builder
        top.append(builder.call_method(builder.use(name + "_record"), "impl", builder.record(*fields)))

    def union(self, top, name):
        builder = self.builder
        top.append(builder.let(name + "_union", builder.call_method_no_argument(builder.use("definer"), "union")))
        top.append(builder.let(name + "_union_type", builder.field(builder.use(name + "_union"), "type")))

    def variant(self, top, union, tag, payload_record):
        """A variant of the union `union` carrying the declared record `payload_record`."""
        builder = self.builder
        top.append(
            builder.let(
                union + "_variant_" + tag,
                builder.call_method(
                    builder.use(union + "_union"),
                    "variant",
                    builder.record(
                        entry("tag", builder.string(tag)),
                        entry("type_ref", builder.field(builder.use(payload_record + "_record"), "type")),
                    ),
                ),
            )
        )

    def declare(self, top, name):
        builder = self.builder
        top.append(
            builder.let(
                name + "_definition", builder.define_function(builder.use("definer"), self.qualifier + "." + name)
            )
        )
        top.append(builder.let(name, builder.field(builder.use(name + "_definition"), "func")))

    def define_function(self, top, name, argument_type, result_type, body_, exception=None):
        """A function of the set, declared ahead with `declare`."""
        builder = self.builder
        record_name = self._record_types.get(id(argument_type))
        if record_name is not None:
            body_ = builder.sequence(
                builder.let("arg", builder.module_builder.as_(builder.use("arg"), self.body_record_type(record_name))),
                *_body_statements(builder, body_)
            )
        set_function(builder, top, self.qualifier, name, argument_type, result_type, body_, exception, False)

    def record_type(self, name):
        """A declared record type, at the module level (signatures)."""
        out = self.builder.field(self.builder.use(name + "_record"), "type")
        self._record_types[id(out)] = name
        return out

    def union_type(self, name):
        """A union type, at the module level."""
        return self.builder.use(name + "_union_type")

    # --- in bodies ---

    def body_record_type(self, name):
        return self.builder.lower(self.builder.field(self.builder.use(name + "_record"), "type"))

    def body_union_type(self, name):
        return self.builder.lower(self.union_type(name))

    def make(self, name, *fields):
        return self.builder.module_builder.as_(self.builder.record(*fields), self.body_record_type(name))

    def union_value(self, union, tag, payload):
        """A value of the union `union`, variant `tag` over the payload record value."""
        builder = self.builder
        return builder.module_builder.as_(
            builder.call(builder.lower(builder.use(union + "_variant_" + tag)), payload), self.body_union_type(union)
        )

    def function(self, name):
        return self.builder.lower(self.builder.use(name))

    def call(self, name, *args):
        builder = self.builder
        if len(args) == 0:
            return builder.call(self.function(name), builder.tuple())
        return builder.call(self.function(name), args[0] if len(args) == 1 else builder.tuple(*args))

    def option_type(self, type_):
        return self.builder.call(self.builder.module_builder.types_option(), type_)

    def some(self, type_, value):
        return self.builder.call_method(self.option_type(type_), "some", value)

    def none(self, type_):
        return self.builder.call_method(self.option_type(type_), "none", self.builder.tuple())

    def list_type(self, type_):
        return self.builder.list_type(type_)

    def new_list(self, type_, *elements):
        return self.builder.call_method(self.builder.list_type(type_), "new", self.builder.tuple(*elements))

    def get(self, list_, i):
        return self.builder.call_method(list_, "get", i)

    def first(self, list_):
        return self.get(list_, self.builder.int_of(0))

    def set_at(self, list_, i, value):
        return self.builder.call_method(list_, "set", self.builder.tuple(i, value))

    def length(self, list_):
        return self.builder.field(list_, "len")

    def empty(self, list_):
        return self.builder.equal(self.length(list_), self.builder.int_of(0))

    def nonempty(self, list_):
        return self.builder.module_builder.operator_gt(self.length(list_), self.builder.int_of(0))

    def tuple_element(self, tuple_, i):
        return self.builder.module_builder.field(tuple_, self.builder.number(i))

    def argument(self, *fields):
        return self.builder.field(self.builder.use("arg"), *fields)

    def argument_element(self, i):
        return self.tuple_element(self.builder.use("arg"), i)

    def panic(self, *parts):
        builder = self.builder
        return builder.module_builder.panic(builder.concatenate(builder.string(self.panic_prefix + ": "), *parts))

    def unwrap(self, option, *what):
        builder = self.builder
        return builder.match_of(
            option, "__unwrapped", None, entry("some", builder.use("__unwrapped")), entry("none", self.panic(*what))
        )

    def true(self):
        return self.builder.module_builder.as_(self.builder.boolean(True), self.builder.module_builder.types_bool())

    def false(self):
        return self.builder.module_builder.as_(self.builder.boolean(False), self.builder.module_builder.types_bool())

    def and_(self, left, right):
        builder = self.builder
        return builder.if_else(left, right, self.false())

    def or_(self, left, right):
        builder = self.builder
        return builder.if_else(left, self.true(), right)

    def same(self, left, right):
        """Two graph values (records with a `uid`) are the same one."""
        return self.builder.equal(self.builder.field(left, "uid"), self.builder.field(right, "uid"))

    def fresh_unique(self):
        return self.builder.call(self.builder.eval_builtin("fresh_unique"), self.builder.tuple())

    def block(self, label, *statements):
        """A block yielding a value: `statements` then the value (the last element); for an `if` or `match` arm, where a
        sequence ending in a value yields nothing."""
        builder = self.builder
        return builder.module_builder.labeled(
            label, builder.sequence(*statements[:-1], builder.module_builder.return_to(label, statements[-1]))
        )

    def while_(self, label, condition, *statements):
        """A loop running `statements` while `condition` holds (`label` its block, unique in the body)."""
        builder = self.builder
        return builder.module_builder.labeled(
            label,
            builder.module_builder.loop(
                builder.sequence(
                    builder.if_only(builder.not_(condition), builder.module_builder.return_label(label)), *statements
                )
            ),
        )

    def for_range(self, label, variable, count, *statements):
        """`variable` from 0 below `count` (an int)."""
        builder = self.builder
        return builder.sequence(
            builder.let(variable, builder.int_of(0)),
            self.while_(
                label,
                builder.module_builder.operator_lt(builder.use(variable), count),
                *statements,
                builder.increment(builder.use(variable))
            ),
        )

    def any_(self, label, list_, bind, condition):
        """Statements (to splice: a binding is local to its sequence) binding `label` (a bool cell record `{value}`) to
        whether some element satisfies `condition`; read the result as `builder.field(builder.use(label), "value")`."""
        builder = self.builder
        return [
            builder.let(label, builder.record(entry("value", self.false()))),
            builder.foreach(
                list_,
                bind,
                builder.if_only(
                    condition, builder.module_builder.set(builder.field(builder.use(label), "value"), self.true())
                ),
            ),
        ]

    def int_type(self):
        return self.builder.module_builder.types_int()

    def long_type(self):
        return self.builder.module_builder.types_long()

    def bool_type(self):
        return self.builder.module_builder.types_bool()

    def string_type(self):
        return self.builder.module_builder.types_string()

    def ubyte_type(self):
        return self.builder.module_builder.builtin("types", "ubyte")

    def ubytes_type(self):
        return self.builder.list_type(self.ubyte_type())

    def unique_type(self):
        return self.builder.module_builder.types_unique()
