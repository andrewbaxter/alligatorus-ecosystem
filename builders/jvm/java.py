"""java.atz: the java target: an output target compiling to JVM class files through jvm_assembler.atz, packed as an
executable jar (jvm_jar.atz). Structured as js_es2020.atz: every value has one JVM type, declarations are the target's
own classes, function dependencies are static methods in classes of their own, and the application gathers the classes
it reaches (docs/java-target.md).

Types: `byte`, `short`, `char`, `int`, `long`, `float`, `double`, `bool`, `string`, `unit`, `void` (java_types.py),
`function{parameters, return_type}` / `function_throws{parameters, return_type, throws}` (method handles),
`array{element}`. Declarations (java_declarations.py): `record{fields}`, `record_declare{name}` /
`record_implementation{record, fields}` (a final class with a named public field per key, a canonical constructor,
`equals`/`hashCode`/`toString` through `ObjectMethods`), `exception_declare{name}` /
`exception_implementation{exception, fields}` (the same extending `java/lang/Exception`), `tagged_declare{name}` /
`tagged_implementation{type, variants}` and `variant{type, key}` (an abstract class with a final subclass per variant
holding `value`: unions and options), `object{name}` / `members{object, methods, fields}` (an interface) and
`method_reference{object, name}`, `implementation{name, object, inner, methods}` / `implementation_new{type}` (an
implementation class over an `inner` field, each method an instance method), `host_class{name}` / `host_interface{name}`
(JDK types whose `members` declares methods and instance fields) and `host_new{class, parameters}` (a JDK constructor),
`static_function{owner, name, type}` (a static method of a class), `static_interface_function{owner, name, type}` (a
static method declared on an interface: its `invokestatic` and method handle hold an `InterfaceMethodref`) and
`static_field{owner, name, type}` (JDK statics), `function_declare{name, parameters, type}` /
`function_implementation{dependency, body}` (a function dependency, a static method packed into a holder class),
`array_new`, `null_of`, `is`, `cast`, `throw` and `panic`.

`java.new(())` -> a module `java_module`: `java_module.run(staged)` compiles the body as the application's `main`;
`java_module.app(())` gathers the units the body reaches (transitively through the dependencies and declared types it
uses), packs the function methods into holder classes, assembles every class and yields the `builtins.app` of the jar
(docs/java-target.md)."""

from .. import target_builder
from ..compress import zip_reader
from ..core import errs, values
from ..source_builder import entry
from ..model.inarybay_shorthands import Library
from ..target_builder import (
    argument,
    aspect_call,
    accessor,
    bind_value_aspects,
    body,
    cast_value,
    count_let,
    code_value_code,
    code_value_ended,
    code_value_has_value,
    code_value_type,
    eresult_code_value_type,
    eresult_string_type,
    has_aspect,
    inner_field,
    loc,
    loc_type,
    aspect_lookup,
    lowered_object_type,
    method,
    construct,
    construct_with,
    ok_code_value,
    outer,
    reinterpret,
    return_method,
    string_type,
    object_type,
    eval_type,
    type_description,
    xx,
)
from . import assembler
from . import class_file
from . import jar as jar_module
from .assembler_tables import ACCESS
from .java_core import (
    EXCEPTION,
    JavaShorthands,
    OBJECT,
    POOL_PACK,
    SORT_REFERENCE,
    TARGET,
    append_code,
    class_of,
    constructor_descriptor,
    constructor_instructions,
    java_code_value,
    descriptor_of,
    empty_needs,
    exception_classes,
    function_type_of,
    host_call,
    host_call_record,
    host_functions,
    instructions_new,
    is_throwable,
    method_descriptor_of,
    module_new_statements,
    objects,
    records,
    return_type_object,
    return_wrapper,
    sort_of,
    staged_constant,
    store_into,
    unit_of,
    java_class_record,
    java_method_record,
    width_of,
)
from .java_declarations import define_declarations, record_unit, tagged_unit, variant_units
from .java_hooks import target_implementation
from .java_jar import JAR_KINDS, fat_jar_statements, jar_functions, jar_objects, jar_record_type, define_jar
from .java_types import NUMERIC, java_array_type, java_string_type, define_types

FILE = "java.atz"
PUBLIC = ACCESS["public"]
STATIC = ACCESS["static"]
DEFINITION_KINDS = [
    "function",
    "function_throws",
    "record",
    "record_declare",
    "record_implementation",
    "exception_declare",
    "exception_implementation",
    "tagged_declare",
    "tagged_implementation",
    "variant",
    "object",
    "host_class",
    "host_interface",
    "host_new",
    "members",
    "method_reference",
    "implementation",
    "implementation_new",
    "static_function",
    "static_interface_function",
    "static_field",
    "array",
    "array_new",
    "null_of",
    "is",
    "cast",
]
DEPENDENCY_FUNCTIONS = [
    ("function_declare", "c_function_declare"),
    ("function_implementation", "c_function_implementation"),
]
HOST_FUNCTIONS = ["jar"]
# zip_reader's error type and text, exported for the callers of `jar` (a malformed archive throws it)
JAR_ERROR = [("jar_error", ("error", "type")), ("jar_error_text", ("error", "text"))]
TYPE_EXPORTS = [(d, obj) for obj, d, *_ in NUMERIC] + [
    ("bool", "type_bool"),
    ("string", "type_string"),
    ("void", "type_void"),
    ("unit", "type_unit"),
]


def _canonical(builder, keyed, label):
    """Statements binding `keys` (canonical order) and `elements` over the host map `keyed` (constkey -> type),
    `descriptors`, the elements' descriptors, `names`, the keys' field names, and `constructor_descriptor`, the
    canonical constructor's descriptor."""
    return [
        builder.let("__keys", builder.list_new(builder.module_builder.types_constkey())),
        builder.foreach(
            keyed,
            "__entry",
            target_builder.push(builder, builder.use("__keys"), builder.field(builder.use("__entry"), "key")),
        ),
        builder.let("keys", builder.call(builder.eval_builtin("constkeys_canonical"), builder.use("__keys"))),
        builder.let("elements", builder.list_new(eval_type(builder))),
        builder.let("descriptors", builder.list_new(string_type(builder))),
        builder.let("names", builder.list_new(string_type(builder))),
        builder.foreach(
            builder.use("keys"),
            "__key",
            builder.sequence(
                builder.let("__type", builder.call_method(keyed, "get", builder.use("__key"))),
                builder.if_only(
                    builder.not_(has_aspect(builder, xx(builder), builder.use("__type"), "aspect_java_type")),
                    return_method(
                        builder,
                        target_builder.error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string(label + ": members must be java types, not "),
                                type_description(builder, builder.use("__type")),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    has_aspect(builder, xx(builder), builder.use("__type"), "aspect_void"),
                    return_method(
                        builder,
                        target_builder.error_code_value(builder, loc(builder), label + ": void is not a member type"),
                    ),
                ),
                target_builder.push(builder, builder.use("elements"), builder.use("__type")),
                target_builder.push(
                    builder, builder.use("descriptors"), descriptor_of(builder, xx(builder), builder.use("__type"))
                ),
                target_builder.push(
                    builder, builder.use("names"), host_call(builder, "host_field_name", builder.use("__key"))
                ),
            ),
        ),
        builder.let("constructor_descriptor", constructor_descriptor(builder, builder.use("descriptors"))),
    ]


def definition_functions(builder, statements, shorthands):
    """`java.<kind>` for DEF_KINDS: const functions over a record of constants."""
    label = "java "

    def define(kind, specification, *body_statements):
        target_builder.const_function(
            builder,
            statements,
            kind + "_definition",
            TARGET + "." + kind,
            body(
                builder,
                *target_builder.const_argument(
                    builder, label + kind, argument(builder, "argument"), specification, "definition"
                ),
                *body_statements,
            ),
        )

    def specification_field(field_name):
        return builder.field(builder.use("definition"), field_name)

    type_members = lambda: [  # noqa: E731
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), builder.use("__parameter_type"), "aspect_java_type")),
            return_method(
                builder,
                target_builder.error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("java function: parameters must be java types, not "),
                        type_description(builder, builder.use("__parameter_type")),
                    ),
                ),
            ),
        ),
        builder.if_only(
            has_aspect(builder, xx(builder), builder.use("__parameter_type"), "aspect_void"),
            return_method(
                builder,
                target_builder.error_code_value(builder, loc(builder), "java function: void is not a parameter type"),
            ),
        ),
    ]
    for kind, with_throws in [("function", False), ("function_throws", True)]:
        fields = [("parameters", ("tuple", "type", eval_type(builder))), ("return_type", "type")] + (
            [("throws", "type")] if with_throws else []
        )
        define(
            kind,
            ("record", fields),
            builder.foreach(specification_field("parameters"), "__parameter_type", builder.sequence(*type_members())),
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), specification_field("return_type"), "aspect_java_type")),
                return_method(
                    builder,
                    target_builder.error_code_value(
                        builder,
                        loc(builder),
                        builder.concatenate(
                            builder.string("java function: return_type must be a java type, not "),
                            type_description(builder, specification_field("return_type")),
                        ),
                    ),
                ),
            ),
            *(
                [
                    builder.if_only(
                        builder.not_(is_throwable(builder, xx(builder), specification_field("throws"))),
                        return_method(
                            builder,
                            target_builder.error_code_value(
                                builder, loc(builder), "java function_throws: throws must be a class or exception type"
                            ),
                        ),
                    )
                ]
                if with_throws
                else []
            ),
            return_method(
                builder,
                ok_code_value(
                    builder,
                    staged_constant(
                        builder,
                        builder.lower(
                            function_type_of(
                                builder,
                                xx(builder),
                                specification_field("parameters"),
                                specification_field("return_type"),
                                (
                                    builder.option_some(eval_type(builder), specification_field("throws"))
                                    if with_throws
                                    else builder.option_none(eval_type(builder))
                                ),
                            )
                        ),
                    ),
                ),
            ),
        )
    # records and exceptions
    define(
        "record",
        ("keyed", "type"),
        *_canonical(builder, builder.use("definition"), "java record"),
        builder.let("__id", target_builder.fresh_unique(builder)),
        builder.let("__symbol", target_builder.symbol_of(builder, builder.string("R"), builder.use("__id"), "$")),
        return_type_object(
            builder,
            construct(
                builder,
                "type_record",
                entry("id", builder.use("__id")),
                entry("symbol", builder.use("__symbol")),
                entry("named", builder.option_none(string_type(builder))),
                entry("implemented", builder.not_(target_builder.bool_false(builder))),
                entry("keys", builder.use("keys")),
                entry("elements", builder.use("elements")),
                entry("names", builder.use("names")),
                entry("super_name", builder.string(OBJECT)),
                entry("constructor_descriptor", builder.use("constructor_descriptor")),
                entry(
                    "unit",
                    builder.option_some(
                        lowered_object_type(builder, "java_unit"),
                        record_unit(
                            builder,
                            shorthands,
                            builder.use("__symbol"),
                            OBJECT,
                            builder.use("names"),
                            builder.use("elements"),
                            builder.use("descriptors"),
                        ),
                    ),
                ),
            ),
        ),
    )
    for kind, super_name, what in [("record", OBJECT, "record"), ("exception", EXCEPTION, "exception")]:
        define(
            kind + "_declare",
            ("record", [("name", "string")]),
            builder.let("__id", target_builder.fresh_unique(builder)),
            return_type_object(
                builder,
                construct(
                    builder,
                    "type_record",
                    entry("id", builder.use("__id")),
                    entry(
                        "symbol",
                        target_builder.symbol_of(builder, specification_field("name"), builder.use("__id"), "$"),
                    ),
                    entry("named", builder.option_some(string_type(builder), specification_field("name"))),
                    entry("implemented", target_builder.bool_false(builder)),
                    entry("keys", builder.list_new(builder.module_builder.types_constkey())),
                    entry("elements", builder.list_new(eval_type(builder))),
                    entry("names", builder.list_new(string_type(builder))),
                    entry("super_name", builder.string(super_name)),
                    entry("constructor_descriptor", builder.string("()V")),
                    entry("unit", builder.option_none(lowered_object_type(builder, "java_unit"))),
                ),
            ),
        )
        define(
            kind + "_implementation",
            ("record", [(what, "type"), ("fields", ("keyed", "type"))]),
            builder.if_only(
                builder.not_(
                    target_builder.and_bool(
                        builder,
                        has_aspect(builder, xx(builder), specification_field(what), "aspect_record"),
                        builder.equal(
                            aspect_call(builder, xx(builder), specification_field(what), "aspect_record", "super_name"),
                            builder.string(super_name),
                        ),
                    )
                ),
                return_method(
                    builder,
                    target_builder.error_code_value(
                        builder,
                        loc(builder),
                        "java " + kind + "_impl: " + what + " must be a java." + kind + "_declare type",
                    ),
                ),
            ),
            *_canonical(builder, specification_field("fields"), "java " + kind + "_implementation"),
            builder.let("__record_type", reinterpret(builder, specification_field(what), "type_record")),
            builder.call_method(
                builder.use("__record_type"),
                "set_fields",
                builder.record(
                    entry("keys", builder.use("keys")),
                    entry("elements", builder.use("elements")),
                    entry("names", builder.use("names")),
                    entry("constructor_descriptor", builder.use("constructor_descriptor")),
                    entry(
                        "unit",
                        record_unit(
                            builder,
                            shorthands,
                            builder.call_method(builder.use("__record_type"), "symbol", builder.tuple()),
                            super_name,
                            builder.use("names"),
                            builder.use("elements"),
                            builder.use("descriptors"),
                        ),
                    ),
                ),
            ),
            return_method(
                builder,
                ok_code_value(
                    builder,
                    target_builder.code_value_no_value(builder, target_builder.code_none(builder, loc(builder))),
                ),
            ),
        )
    # tagged unions
    define(
        "tagged_declare",
        ("record", [("name", "string")]),
        builder.let("__id", target_builder.fresh_unique(builder)),
        return_type_object(
            builder,
            construct(
                builder,
                "type_tagged",
                entry("id", builder.use("__id")),
                entry(
                    "symbol", target_builder.symbol_of(builder, specification_field("name"), builder.use("__id"), "$")
                ),
                entry("named", builder.option_some(string_type(builder), specification_field("name"))),
                entry("implemented", target_builder.bool_false(builder)),
                entry(
                    "variants",
                    builder.list_new(
                        builder.record(
                            entry("key", builder.module_builder.types_constkey()), entry("type", eval_type(builder))
                        )
                    ),
                ),
                entry("unit", builder.option_none(lowered_object_type(builder, "java_unit"))),
                entry("java_units", builder.list_new(lowered_object_type(builder, "java_unit"))),
            ),
        ),
    )
    define(
        "tagged_implementation",
        ("record", [("type", "type"), ("variants", ("keyed", "type"))]),
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), specification_field("type"), "aspect_tagged")),
            return_method(
                builder,
                target_builder.error_code_value(
                    builder, loc(builder), "java tagged_implementation: type must be a java.tagged_declare type"
                ),
            ),
        ),
        *_canonical(builder, specification_field("variants"), "java tagged_implementation"),
        builder.let(
            "__variants",
            builder.list_new(
                builder.record(entry("key", builder.module_builder.types_constkey()), entry("type", eval_type(builder)))
            ),
        ),
        target_builder.zip_lists(
            builder,
            builder.use("keys"),
            builder.use("elements"),
            "__variant_key",
            "__variant_type",
            eval_type(builder),
            target_builder.push(
                builder,
                builder.use("__variants"),
                builder.record(
                    entry("key", builder.use("__variant_key")), entry("type", builder.use("__variant_type"))
                ),
            ),
        ),
        builder.let("__tagged_type", reinterpret(builder, specification_field("type"), "type_tagged")),
        builder.call_method(
            builder.use("__tagged_type"),
            "set_variants",
            builder.record(
                entry("variants", builder.use("__variants")),
                entry(
                    "unit",
                    tagged_unit(
                        builder,
                        shorthands,
                        builder.call_method(builder.use("__tagged_type"), "symbol", builder.tuple()),
                        builder.use("keys"),
                    ),
                ),
                entry(
                    "java_units",
                    variant_units(
                        builder,
                        shorthands,
                        builder.call_method(builder.use("__tagged_type"), "symbol", builder.tuple()),
                        builder.use("keys"),
                        builder.use("elements"),
                    ),
                ),
            ),
        ),
        return_method(
            builder,
            ok_code_value(
                builder, target_builder.code_value_no_value(builder, target_builder.code_none(builder, loc(builder)))
            ),
        ),
    )
    define(
        "variant",
        ("record", [("type", "type"), ("key", "key")]),
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), specification_field("type"), "aspect_tagged")),
            return_method(
                builder,
                target_builder.error_code_value(
                    builder, loc(builder), "java variant: type must be a tagged union type"
                ),
            ),
        ),
        builder.let(
            "__variants",
            builder.call_method(
                reinterpret(builder, specification_field("type"), "type_tagged"), "variants", builder.tuple()
            ),
        ),
        builder.let("__variant_index", builder.record(entry("value", builder.int_of(-1)))),
        count_let(builder, "__variant_counter"),
        builder.foreach(
            builder.use("__variants"),
            "__variant",
            builder.sequence(
                builder.if_only(
                    builder.equal(builder.field(builder.use("__variant"), "key"), specification_field("key")),
                    builder.module_builder.set(
                        builder.field(builder.use("__variant_index"), "value"),
                        builder.field(builder.use("__variant_counter"), "value"),
                    ),
                ),
                builder.increment(builder.field(builder.use("__variant_counter"), "value")),
            ),
        ),
        builder.if_only(
            builder.module_builder.operator_lt(
                builder.field(builder.use("__variant_index"), "value"), builder.int_of(0)
            ),
            return_method(
                builder,
                target_builder.error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("java variant: no variant "),
                        target_builder.key_string(builder, specification_field("key")),
                    ),
                ),
            ),
        ),
        return_wrapper(
            builder,
            construct(
                builder,
                "type_variant",
                entry("type", specification_field("type")),
                entry("key", specification_field("key")),
                entry("index", builder.field(builder.use("__variant_index"), "value")),
                entry(
                    "payload",
                    builder.field(
                        builder.call_method(
                            builder.use("__variants"), "get", builder.field(builder.use("__variant_index"), "value")
                        ),
                        "type",
                    ),
                ),
            ),
        ),
    )
    # interfaces and host classes
    member_record_type = builder.record(
        entry("key", builder.module_builder.types_constkey()),
        entry("name", string_type(builder)),
        entry("type", eval_type(builder)),
    )
    for kind, host, is_interface in [
        ("object", False, True),
        ("host_class", True, False),
        ("host_interface", True, True),
    ]:
        define(
            kind,
            ("record", [("name", "string")]),
            return_type_object(
                builder,
                construct(
                    builder,
                    "type_object",
                    entry("id", target_builder.fresh_unique(builder)),
                    entry(
                        "name",
                        (
                            specification_field("name")
                            if host
                            else target_builder.symbol_of(
                                builder, specification_field("name"), target_builder.fresh_unique(builder), "$"
                            )
                        ),
                    ),
                    entry("host", builder.module_builder.as_(builder.boolean(host), target_builder.bool_type(builder))),
                    entry(
                        "interface",
                        builder.module_builder.as_(builder.boolean(is_interface), target_builder.bool_type(builder)),
                    ),
                    entry("methods", builder.list_new(member_record_type)),
                    entry("fields", builder.list_new(member_record_type)),
                    entry("unit", builder.option_none(lowered_object_type(builder, "java_unit"))),
                ),
            ),
        )
    define(
        "members",
        ("record", [("object", "type"), ("methods", ("map", "type")), ("fields", ("map", "type"))]),
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), specification_field("object"), "aspect_object")),
            return_method(
                builder,
                target_builder.error_code_value(
                    builder, loc(builder), "java members: object must be a java.object or host type"
                ),
            ),
        ),
        builder.let("__object_type", reinterpret(builder, specification_field("object"), "type_object")),
        builder.let("__methods", builder.list_new(member_record_type)),
        builder.let("__fields", builder.list_new(member_record_type)),
        builder.foreach(
            specification_field("fields"),
            "__field_entry",
            builder.sequence(
                builder.if_only(
                    builder.not_(builder.call_method(builder.use("__object_type"), "host", builder.tuple())),
                    return_method(
                        builder,
                        target_builder.error_code_value(
                            builder, loc(builder), "java members: a java.object interface has no fields"
                        ),
                    ),
                ),
                builder.if_only(
                    builder.not_(
                        has_aspect(
                            builder,
                            xx(builder),
                            builder.field(builder.use("__field_entry"), "value"),
                            "aspect_java_type",
                        )
                    ),
                    return_method(
                        builder,
                        target_builder.error_code_value(
                            builder, loc(builder), "java members: fields must be java types"
                        ),
                    ),
                ),
                builder.if_only(
                    has_aspect(
                        builder, xx(builder), builder.field(builder.use("__field_entry"), "value"), "aspect_void"
                    ),
                    return_method(
                        builder,
                        target_builder.error_code_value(
                            builder, loc(builder), "java members: void is not a field type"
                        ),
                    ),
                ),
                target_builder.push(
                    builder,
                    builder.use("__fields"),
                    builder.record(
                        entry(
                            "key",
                            builder.module_builder.as_(
                                builder.field(builder.use("__field_entry"), "key"),
                                builder.module_builder.types_constkey(),
                            ),
                        ),
                        entry("name", builder.field(builder.use("__field_entry"), "key")),
                        entry("type", builder.field(builder.use("__field_entry"), "value")),
                    ),
                ),
            ),
        ),
        builder.let("__method_records", builder.list_new(builder.lower(builder.use("java_method_record_type")))),
        builder.foreach(
            specification_field("methods"),
            "__method_entry",
            builder.sequence(
                builder.let("__method_name", builder.field(builder.use("__method_entry"), "key")),
                builder.let("__method_type", builder.field(builder.use("__method_entry"), "value")),
                builder.if_only(
                    builder.not_(has_aspect(builder, xx(builder), builder.use("__method_type"), "aspect_function")),
                    return_method(
                        builder,
                        target_builder.error_code_value(
                            builder, loc(builder), "java members: methods must be java.function types"
                        ),
                    ),
                ),
                target_builder.push(
                    builder,
                    builder.use("__methods"),
                    builder.record(
                        entry(
                            "key",
                            builder.module_builder.as_(
                                builder.use("__method_name"), builder.module_builder.types_constkey()
                            ),
                        ),
                        entry("name", builder.use("__method_name")),
                        entry("type", builder.use("__method_type")),
                    ),
                ),
                target_builder.push(
                    builder,
                    builder.use("__method_records"),
                    java_method_record(
                        builder,
                        builder.use("__method_name"),
                        method_descriptor_of(builder, xx(builder), builder.use("__method_type")),
                        builder.int_of(PUBLIC | ACCESS["abstract"]),
                        instructions_new(builder),
                        exception_classes(
                            builder,
                            xx(builder),
                            aspect_call(
                                builder, xx(builder), builder.use("__method_type"), "aspect_function", "throws"
                            ),
                        ),
                    ),
                ),
            ),
        ),
        builder.call_method(
            builder.use("__object_type"),
            "set_members",
            builder.record(
                entry("methods", builder.use("__methods")),
                entry("fields", builder.use("__fields")),
                entry(
                    "unit",
                    builder.if_else(
                        builder.call_method(builder.use("__object_type"), "host", builder.tuple()),
                        builder.option_none(lowered_object_type(builder, "java_unit")),
                        builder.option_some(
                            lowered_object_type(builder, "java_unit"),
                            unit_of(
                                builder,
                                shorthands,
                                builder.call_method(builder.use("__object_type"), "name", builder.tuple()),
                                "class",
                                java_class_record(
                                    builder,
                                    builder.call_method(builder.use("__object_type"), "name", builder.tuple()),
                                    builder.string(OBJECT),
                                    builder.list_new(string_type(builder)),
                                    builder.int_of(PUBLIC | ACCESS["interface"] | ACCESS["abstract"]),
                                    builder.list_new(builder.lower(builder.use("java_field_record_type"))),
                                    builder.use("__method_records"),
                                ),
                                empty_needs(builder),
                                loc(builder),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        return_method(
            builder,
            ok_code_value(
                builder, target_builder.code_value_no_value(builder, target_builder.code_none(builder, loc(builder)))
            ),
        ),
    )
    define(
        "method_reference",
        ("record", [("object", "type"), ("name", "string")]),
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), specification_field("object"), "aspect_object")),
            return_method(
                builder,
                target_builder.error_code_value(
                    builder, loc(builder), "java method_reference: object must be a java.object type"
                ),
            ),
        ),
        builder.let("__object_type", reinterpret(builder, specification_field("object"), "type_object")),
        builder.let("__signature", builder.record(entry("value", builder.option_none(eval_type(builder))))),
        builder.foreach(
            builder.call_method(builder.use("__object_type"), "methods", builder.tuple()),
            "__method",
            builder.if_only(
                builder.equal(builder.field(builder.use("__method"), "name"), specification_field("name")),
                builder.module_builder.set(
                    builder.field(builder.use("__signature"), "value"),
                    builder.option_some(eval_type(builder), builder.field(builder.use("__method"), "type")),
                ),
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use("__signature"), "value", "is_some")),
            return_method(
                builder,
                target_builder.error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("java method_reference: no method "), specification_field("name")
                    ),
                ),
            ),
        ),
        return_wrapper(
            builder,
            construct(
                builder,
                "type_method_reference",
                entry("object", specification_field("object")),
                entry("name", specification_field("name")),
                entry("sig", builder.field(builder.use("__signature"), "value", "value")),
            ),
        ),
    )
    _implementation_definition(builder, statements, shorthands, define, specification_field)
    define(
        "implementation_new",
        ("record", [("type", "type")]),
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), specification_field("type"), "aspect_implementation")),
            return_method(
                builder,
                target_builder.error_code_value(
                    builder, loc(builder), "java implementation_new: type must be a java.implementation type"
                ),
            ),
        ),
        return_wrapper(
            builder, construct(builder, "type_implementation_new", entry("type", specification_field("type")))
        ),
    )
    define(
        "host_new",
        ("record", [("class", "type"), ("parameters", ("tuple", "type", eval_type(builder)))]),
        builder.if_only(
            builder.not_(
                target_builder.and_bool(
                    builder,
                    has_aspect(builder, xx(builder), specification_field("class"), "aspect_object"),
                    aspect_call(builder, xx(builder), specification_field("class"), "aspect_object", "host"),
                )
            ),
            return_method(
                builder,
                target_builder.error_code_value(
                    builder, loc(builder), "java host_new: class must be a java.host_class type"
                ),
            ),
        ),
        builder.foreach(specification_field("parameters"), "__parameter_type", builder.sequence(*type_members())),
        return_wrapper(
            builder,
            construct(
                builder,
                "type_host_new",
                entry("class", specification_field("class")),
                entry("parameters", specification_field("parameters")),
            ),
        ),
    )
    for kind, is_field, on_interface in [
        ("static_function", False, False),
        ("static_interface_function", False, True),
        ("static_field", True, False),
    ]:
        define(
            kind,
            ("record", [("owner", "string"), ("name", "string"), ("type", "type")]),
            builder.if_only(
                builder.not_(
                    has_aspect(
                        builder,
                        xx(builder),
                        specification_field("type"),
                        "aspect_java_type" if is_field else "aspect_function",
                    )
                ),
                return_method(
                    builder,
                    target_builder.error_code_value(
                        builder,
                        loc(builder),
                        "java " + kind + ": type must be a java" + (" type" if is_field else ".function type"),
                    ),
                ),
            ),
            return_wrapper(
                builder,
                construct(
                    builder,
                    "java_static",
                    entry("owner", specification_field("owner")),
                    entry("name", specification_field("name")),
                    entry("type", specification_field("type")),
                    entry(
                        "is_field",
                        builder.module_builder.as_(builder.boolean(is_field), target_builder.bool_type(builder)),
                    ),
                    entry(
                        "is_interface",
                        builder.module_builder.as_(builder.boolean(on_interface), target_builder.bool_type(builder)),
                    ),
                    entry("unit", builder.option_none(lowered_object_type(builder, "java_unit"))),
                ),
            ),
        )
    # arrays, nulls, instanceof and checkcast
    element_checks = [
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), specification_field("element"), "aspect_java_type")),
            return_method(
                builder, target_builder.error_code_value(builder, loc(builder), "java array: elem must be a java type")
            ),
        ),
        builder.if_only(
            has_aspect(builder, xx(builder), specification_field("element"), "aspect_void"),
            return_method(
                builder,
                target_builder.error_code_value(builder, loc(builder), "java array: void is not an element type"),
            ),
        ),
    ]
    define(
        "array",
        ("record", [("element", "type")]),
        *element_checks,
        return_type_object(
            builder,
            construct(
                builder,
                "type_array",
                entry("element", specification_field("element")),
                entry("descriptor", descriptor_of(builder, xx(builder), specification_field("element"))),
            ),
        ),
    )
    define(
        "array_new",
        ("record", [("element", "type")]),
        *element_checks,
        return_wrapper(
            builder,
            construct(
                builder,
                "type_array_new",
                entry("element", specification_field("element")),
                entry("descriptor", descriptor_of(builder, xx(builder), specification_field("element"))),
            ),
        ),
    )

    def ref_ok(kind):
        return [
            builder.if_only(
                builder.not_(
                    target_builder.and_bool(
                        builder,
                        has_aspect(builder, xx(builder), specification_field("type"), "aspect_java_type"),
                        builder.equal(
                            sort_of(builder, xx(builder), specification_field("type")), builder.int_of(SORT_REFERENCE)
                        ),
                    )
                ),
                return_method(
                    builder,
                    target_builder.error_code_value(
                        builder, loc(builder), "java " + kind + ": type must be a java reference type"
                    ),
                ),
            )
        ]

    define(
        "null_of",
        ("record", [("type", "type")]),
        *ref_ok("null_of"),
        return_method(
            builder,
            ok_code_value(
                builder,
                java_code_value(
                    builder,
                    target_builder.code_none(builder, loc(builder)),
                    specification_field("type"),
                    shorthands.operand("constant_null"),
                ),
            ),
        ),
    )
    for kind, object_name in [("is", "type_is"), ("cast", "type_cast")]:
        define(
            kind,
            ("record", [("type", "type")]),
            *ref_ok(kind),
            return_wrapper(builder, construct(builder, object_name, entry("type", specification_field("type")))),
        )


def _function_return(
    builder,
    shorthands,
    module_context,
    name,
    function_location,
    return_type,
    body_value,
    out,
    fail_message,
    fail_errors,
):
    """Statements appending to `out` the end of a function body whose result is `body_value` (the body's code value) and
    whose declared result type is `return_type`: a void function's `return` (a body yielding a value is the error), a
    valued function's result converted to `return_type`, loaded and returned (a body yielding none, or one that ended,
    is the error); `fail_message(message)` / `fail_errors(errors)` leave with the error."""
    return [
        builder.let(
            "returns",
            target_builder.and_bool(
                builder,
                builder.not_(code_value_ended(builder, body_value)),
                builder.not_(has_aspect(builder, module_context, return_type, "aspect_void")),
            ),
        ),
        builder.if_only(
            builder.not_(builder.use("returns")), append_code(builder, out, code_value_code(builder, body_value))
        ),
        builder.if_only(
            target_builder.and_bool(
                builder,
                builder.not_(code_value_ended(builder, body_value)),
                has_aspect(builder, module_context, return_type, "aspect_void"),
            ),
            builder.sequence(
                builder.if_only(
                    code_value_has_value(builder, body_value),
                    fail_message(
                        builder.concatenate(
                            builder.string("function "),
                            name,
                            builder.string(" returns void but its body yields a value"),
                        )
                    ),
                ),
                target_builder.push(builder, out, shorthands.opcode("return")),
            ),
        ),
        builder.if_only(
            target_builder.and_bool(
                builder, builder.use("returns"), builder.not_(code_value_has_value(builder, body_value))
            ),
            fail_message(
                builder.concatenate(
                    builder.string("function "), name, builder.string(" returns a value but its body yields none")
                )
            ),
        ),
        builder.if_only(
            builder.use("returns"),
            builder.match_eresult(
                cast_value(builder, module_context, function_location, return_type, body_value),
                "__result_value",
                builder.sequence(
                    append_code(builder, out, code_value_code(builder, builder.use("__result_value"))),
                    builder.foreach(
                        host_call_record(
                            builder,
                            "host_load",
                            entry("xx", module_context),
                            entry(
                                "value",
                                reinterpret(
                                    builder,
                                    target_builder.code_value_value(builder, builder.use("__result_value")),
                                    "java_value",
                                ),
                            ),
                        ),
                        "__instruction",
                        target_builder.push(builder, out, builder.use("__instruction")),
                    ),
                    target_builder.push(
                        builder,
                        out,
                        shorthands.symbolic_instruction(
                            "no_operand",
                            opcode=host_call_record(
                                builder, "host_return_opcode", entry("xx", module_context), entry("type", return_type)
                            ),
                        ),
                    ),
                ),
                fail_errors(builder.use("__result_value")),
            ),
        ),
    ]


def _implementation_definition(builder, statements, shorthands, define, specification_field):
    """`impl{name, object, inner, methods}`: a class implementing the interface over an `inner` field; each method an
    instance method compiled now from its staged body in a builder of its own (`this` in local 0, the parameters from
    local 1, `inner` after them), its errors the definition's; the class unit's needs are the methods' merged."""
    methods_specification = (
        "map",
        ("record", [("parameters", ("tuple", "string", string_type(builder))), ("body", "expr")]),
    )
    signature_method = builder.use("__signature_method")
    signature = builder.field(signature_method, "type")
    define(
        "implementation",
        ("record", [("name", "string"), ("object", "type"), ("inner", "type"), ("methods", methods_specification)]),
        builder.if_only(
            builder.not_(
                target_builder.and_bool(
                    builder,
                    has_aspect(builder, xx(builder), specification_field("object"), "aspect_object"),
                    builder.not_(
                        aspect_call(builder, xx(builder), specification_field("object"), "aspect_object", "host")
                    ),
                )
            ),
            return_method(
                builder,
                target_builder.error_code_value(
                    builder, loc(builder), "java implementation: object must be a java.object type"
                ),
            ),
        ),
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), specification_field("inner"), "aspect_java_type")),
            return_method(
                builder,
                target_builder.error_code_value(
                    builder, loc(builder), "java implementation: inner must be a java type"
                ),
            ),
        ),
        builder.let("__object_type", reinterpret(builder, specification_field("object"), "type_object")),
        builder.let("__object_methods", builder.call_method(builder.use("__object_type"), "methods", builder.tuple())),
        builder.let("__id", target_builder.fresh_unique(builder)),
        builder.let(
            "__symbol", target_builder.symbol_of(builder, specification_field("name"), builder.use("__id"), "$")
        ),
        builder.let("__inner_descriptor", descriptor_of(builder, xx(builder), specification_field("inner"))),
        builder.let("__needed_functions", builder.list_new(lowered_object_type(builder, "java_unit"))),
        builder.let("__needed_types", builder.list_new(lowered_object_type(builder, "java_unit"))),
        builder.let("__needed_uses", builder.list_new(lowered_object_type(builder, "java_dependency_use"))),
        builder.let("__method_records", builder.list_new(builder.lower(builder.use("java_method_record_type")))),
        target_builder.push(
            builder,
            builder.use("__method_records"),
            java_method_record(
                builder,
                builder.string("<init>"),
                builder.concatenate(builder.string("("), builder.use("__inner_descriptor"), builder.string(")V")),
                builder.int_of(PUBLIC),
                constructor_instructions(
                    builder,
                    shorthands,
                    xx(builder),
                    builder.use("__symbol"),
                    builder.string(OBJECT),
                    builder.list_new(string_type(builder), builder.string("inner")),
                    builder.list_new(eval_type(builder), specification_field("inner")),
                ),
            ),
        ),
        builder.let(
            "__implementation_methods",
            builder.list_new(
                builder.record(
                    entry("key", builder.module_builder.types_constkey()),
                    entry("name", string_type(builder)),
                    entry("type", eval_type(builder)),
                )
            ),
        ),
        builder.foreach(
            builder.use("__object_methods"),
            "__signature_method",
            builder.sequence(
                builder.if_only(
                    builder.not_(
                        builder.call_method(
                            specification_field("methods"), "has", builder.field(signature_method, "name")
                        )
                    ),
                    return_method(
                        builder,
                        target_builder.error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("java implementation misses the method "),
                                builder.field(signature_method, "name"),
                            ),
                        ),
                    ),
                ),
                builder.let(
                    "__method_entry",
                    builder.call_method(specification_field("methods"), "get", builder.field(signature_method, "name")),
                ),
                builder.let(
                    "__method_parameters", aspect_call(builder, xx(builder), signature, "aspect_function", "parameters")
                ),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            builder.field(builder.field(builder.use("__method_entry"), "parameters"), "len"),
                            builder.field(builder.use("__method_parameters"), "len"),
                        )
                    ),
                    return_method(
                        builder,
                        target_builder.error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("java implementation method "),
                                builder.field(signature_method, "name"),
                                builder.string(" names a parameter per argument"),
                            ),
                        ),
                    ),
                ),
                builder.let("__parameters", builder.list_new(builder.lower(builder.use("java_parameter_record_type")))),
                builder.let("__slot", builder.record(entry("value", builder.int_of(1)))),
                target_builder.zip_lists(
                    builder,
                    builder.field(builder.use("__method_entry"), "parameters"),
                    builder.use("__method_parameters"),
                    "__parameter_name",
                    "__parameter_type",
                    eval_type(builder),
                    builder.sequence(
                        target_builder.push(
                            builder,
                            builder.use("__parameters"),
                            builder.module_builder.as_(
                                builder.record(
                                    entry("name", builder.use("__parameter_name")),
                                    entry("type", builder.use("__parameter_type")),
                                ),
                                builder.lower(builder.use("java_parameter_record_type")),
                            ),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("__slot"), "value"),
                            builder.module_builder.operator_add(
                                builder.field(builder.use("__slot"), "value"),
                                width_of(builder, xx(builder), builder.use("__parameter_type")),
                            ),
                        ),
                    ),
                ),
                target_builder.push(
                    builder,
                    builder.use("__parameters"),
                    builder.module_builder.as_(
                        builder.record(
                            entry("name", builder.string("inner")), entry("type", specification_field("inner"))
                        ),
                        builder.lower(builder.use("java_parameter_record_type")),
                    ),
                ),
                builder.let(
                    "__function_location",
                    builder.call(
                        builder.eval_builtin("expr_loc"), builder.field(builder.use("__method_entry"), "body")
                    ),
                ),
                *module_new_statements(builder, target_builder.fresh_unique(builder)),
                builder.let(
                    "__result_value",
                    target_builder.unwrap_code_value_method(
                        builder,
                        builder.call_method(
                            builder.use("new_module"),
                            "lower",
                            builder.record(
                                entry("parameters", builder.use("__parameters")),
                                entry(
                                    "exception",
                                    aspect_call(builder, xx(builder), signature, "aspect_function", "throws"),
                                ),
                                entry("base", builder.int_of(1)),
                                entry("body", builder.field(builder.use("__method_entry"), "body")),
                            ),
                        ),
                    ),
                ),
                builder.let("__instructions", instructions_new(builder)),
                target_builder.push(
                    builder, builder.use("__instructions"), shorthands.local("aload", builder.int_of(0))
                ),
                target_builder.push(
                    builder,
                    builder.use("__instructions"),
                    shorthands.field(
                        "getfield", builder.use("__symbol"), builder.string("inner"), builder.use("__inner_descriptor")
                    ),
                ),
                store_into(
                    builder,
                    builder.use("__instructions"),
                    builder.field(builder.use("__slot"), "value"),
                    specification_field("inner"),
                ),
                *_function_return(
                    builder,
                    shorthands,
                    xx(builder),
                    builder.field(signature_method, "name"),
                    builder.use("__function_location"),
                    aspect_call(builder, xx(builder), signature, "aspect_function", "return_type"),
                    builder.use("__result_value"),
                    builder.use("__instructions"),
                    lambda message: return_method(
                        builder, target_builder.error_code_value(builder, builder.use("__function_location"), message)
                    ),
                    lambda errors: return_method(builder, builder.eresult_errors(code_value_type(builder), errors)),
                ),
                builder.let("__needs", builder.call_method(builder.use("new_module"), "needs", builder.tuple())),
                builder.foreach(
                    builder.call_method(builder.use("__needs"), "funcs", builder.tuple()),
                    "__needed_function",
                    target_builder.push(builder, builder.use("__needed_functions"), builder.use("__needed_function")),
                ),
                builder.foreach(
                    builder.call_method(builder.use("__needs"), "type_units", builder.tuple()),
                    "__needed_function",
                    target_builder.push(builder, builder.use("__needed_types"), builder.use("__needed_function")),
                ),
                builder.foreach(
                    builder.call_method(builder.use("__needs"), "uses", builder.tuple()),
                    "__needed_function",
                    target_builder.push(builder, builder.use("__needed_uses"), builder.use("__needed_function")),
                ),
                target_builder.push(
                    builder,
                    builder.use("__method_records"),
                    java_method_record(
                        builder,
                        builder.field(signature_method, "name"),
                        method_descriptor_of(builder, xx(builder), signature),
                        builder.int_of(PUBLIC),
                        builder.call_method(builder.use("new_module"), "resolve_guards", builder.use("__instructions")),
                        exception_classes(
                            builder,
                            xx(builder),
                            aspect_call(builder, xx(builder), signature, "aspect_function", "throws"),
                        ),
                    ),
                ),
                target_builder.push(
                    builder,
                    builder.use("__implementation_methods"),
                    builder.record(
                        entry("key", builder.field(signature_method, "key")),
                        entry("name", builder.field(signature_method, "name")),
                        entry("type", signature),
                    ),
                ),
            ),
        ),
        builder.let(
            "__unit",
            unit_of(
                builder,
                shorthands,
                builder.use("__symbol"),
                "class",
                java_class_record(
                    builder,
                    builder.use("__symbol"),
                    builder.string(OBJECT),
                    builder.list_new(
                        string_type(builder), builder.call_method(builder.use("__object_type"), "name", builder.tuple())
                    ),
                    builder.int_of(PUBLIC | ACCESS["final"] | ACCESS["super"]),
                    builder.list_new(
                        builder.lower(builder.use("java_field_record_type")),
                        builder.module_builder.as_(
                            builder.record(
                                entry("name", builder.string("inner")),
                                entry("descriptor", builder.use("__inner_descriptor")),
                                entry("flags", builder.int_of(PUBLIC | ACCESS["final"])),
                            ),
                            builder.lower(builder.use("java_field_record_type")),
                        ),
                    ),
                    builder.use("__method_records"),
                ),
                construct(
                    builder,
                    "java_needs",
                    entry("id", target_builder.fresh_unique(builder)),
                    entry("funcs", builder.use("__needed_functions")),
                    entry("type_units", builder.use("__needed_types")),
                    entry("uses", builder.use("__needed_uses")),
                ),
                loc(builder),
            ),
        ),
        return_type_object(
            builder,
            construct(
                builder,
                "type_implementation",
                entry("id", builder.use("__id")),
                entry("symbol", builder.use("__symbol")),
                entry("name", specification_field("name")),
                entry("object", specification_field("object")),
                entry("inner", specification_field("inner")),
                entry("methods", builder.use("__implementation_methods")),
                entry("unit", builder.use("__unit")),
            ),
        ),
    )


# --- the builder's methods ---


def module_methods(builder, statements, shorthands):
    library = Library(builder, "java_mod", "java")
    accessor(
        builder,
        statements,
        "java_module",
        "xx",
        builder.call(builder.module_builder.types_option(), builder.types_expr_context()),
    )
    statements.append(
        builder.method_implementation(
            builder.use("java_module"),
            "set_xx",
            builder.types_expr_context(),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.module_builder.set(
                    inner_field(builder, "xx"), builder.option_some(builder.types_expr_context(), builder.use("arg"))
                )
            ),
        )
    )
    method(
        builder,
        statements,
        "java_module",
        "fresh_local",
        shorthands.int,
        shorthands.int,
        builder.sequence(
            builder.let("local_count", inner_field(builder, "locals")),
            builder.module_builder.set(
                inner_field(builder, "locals"),
                builder.module_builder.operator_add(builder.use("local_count"), builder.use("arg")),
            ),
            builder.return_(builder.use("local_count")),
        ),
    )
    method(
        builder,
        statements,
        "java_module",
        "label_fresh",
        builder.tuple(),
        shorthands.int,
        builder.sequence(
            builder.let("fresh_number", inner_field(builder, "fresh_count")),
            builder.increment(inner_field(builder, "fresh_count")),
            builder.return_(builder.use("fresh_number")),
        ),
    )
    method(
        builder,
        statements,
        "java_module",
        "label_of",
        builder.types_jump_key(),
        shorthands.int,
        body(
            builder,
            builder.foreach(
                inner_field(builder, "labels"),
                "label_entry",
                builder.if_only(
                    builder.equal(builder.field(builder.use("label_entry"), "key"), builder.use("arg")),
                    return_method(builder, builder.field(builder.use("label_entry"), "label")),
                ),
            ),
            builder.let("fresh_number", inner_field(builder, "fresh_count")),
            builder.increment(inner_field(builder, "fresh_count")),
            target_builder.push(
                builder,
                inner_field(builder, "labels"),
                builder.module_builder.as_(
                    builder.record(entry("key", builder.use("arg")), entry("label", builder.use("fresh_number"))),
                    builder.lower(builder.use("java_label_record_type")),
                ),
            ),
            builder.return_(builder.use("fresh_number")),
        ),
    )
    # the local carrying a block's value into its landing (allocated at the first exit or landing naming it)
    method(
        builder,
        statements,
        "java_module",
        "exit_local",
        builder.tuple(builder.types_jump_key(), shorthands.int),
        shorthands.int,
        body(
            builder,
            builder.foreach(
                inner_field(builder, "exits"),
                "slot_entry",
                builder.if_only(
                    builder.equal(builder.field(builder.use("slot_entry"), "key"), library.argument_element(0)),
                    return_method(builder, builder.field(builder.use("slot_entry"), "index")),
                ),
            ),
            builder.let("local_count", inner_field(builder, "locals")),
            builder.module_builder.set(
                inner_field(builder, "locals"),
                builder.module_builder.operator_add(builder.use("local_count"), library.argument_element(1)),
            ),
            target_builder.push(
                builder,
                inner_field(builder, "exits"),
                builder.module_builder.as_(
                    builder.record(
                        entry("key", library.argument_element(0)), entry("index", builder.use("local_count"))
                    ),
                    builder.lower(builder.use("java_slot_record_type")),
                ),
            ),
            builder.return_(builder.use("local_count")),
        ),
    )
    # the local holding a landing's exception
    method(
        builder,
        statements,
        "java_module",
        "exc_local",
        builder.types_jump_key(),
        shorthands.int,
        body(
            builder,
            builder.foreach(
                inner_field(builder, "exception_slots"),
                "slot_entry",
                builder.if_only(
                    builder.equal(builder.field(builder.use("slot_entry"), "key"), builder.use("arg")),
                    return_method(builder, builder.field(builder.use("slot_entry"), "index")),
                ),
            ),
            builder.let("local_count", inner_field(builder, "locals")),
            builder.increment(inner_field(builder, "locals")),
            target_builder.push(
                builder,
                inner_field(builder, "exception_slots"),
                builder.module_builder.as_(
                    builder.record(entry("key", builder.use("arg")), entry("index", builder.use("local_count"))),
                    builder.lower(builder.use("java_slot_record_type")),
                ),
            ),
            builder.return_(builder.use("local_count")),
        ),
    )
    # a declared type's class among this builder's units, once
    method(
        builder,
        statements,
        "java_module",
        "use_unit",
        object_type(builder, "java_unit"),
        builder.tuple(),
        body(
            builder,
            builder.foreach(
                inner_field(builder, "type_units"),
                "type_unit_entry",
                builder.if_only(
                    builder.equal(
                        builder.call_method(builder.use("type_unit_entry"), "symbol", builder.tuple()),
                        builder.call_method(builder.use("arg"), "symbol", builder.tuple()),
                    ),
                    return_method(builder, builder.tuple()),
                ),
            ),
            target_builder.push(builder, inner_field(builder, "type_units"), builder.use("arg")),
            builder.return_(builder.tuple()),
        ),
    )
    # the exception destinations transferred to (a guard, a throw, a landing's way on): a catch landing is emitted
    # only when some transfer reaches it
    method(
        builder,
        statements,
        "java_module",
        "dest_used",
        builder.types_jump_key(),
        builder.tuple(),
        builder.sequence(
            target_builder.push(builder, inner_field(builder, "dests"), builder.use("arg")),
            builder.return_(builder.tuple()),
        ),
    )
    method(
        builder,
        statements,
        "java_module",
        "dest_is_used",
        builder.types_jump_key(),
        shorthands.bool,
        body(
            builder,
            builder.foreach(
                inner_field(builder, "dests"),
                "destination",
                builder.if_only(
                    builder.equal(builder.use("destination"), builder.use("arg")),
                    return_method(builder, library.true()),
                ),
            ),
            builder.return_(library.false()),
        ),
    )
    # the landings' classes: `landing_classes` a landing catching a class, `landing_parents` a landing passing the
    # exception on to its parent landing (none: out of the function, whose exception class it is)
    method(
        builder,
        statements,
        "java_module",
        "landing_classes",
        builder.record(entry("key", builder.types_jump_key()), entry("class", shorthands.string_type)),
        builder.tuple(),
        builder.sequence(
            target_builder.push(
                builder,
                inner_field(builder, "landing_classes"),
                builder.module_builder.as_(
                    builder.record(entry("key", argument(builder, "key")), entry("class", argument(builder, "class"))),
                    builder.lower(builder.use("java_landing_class_record_type")),
                ),
            ),
            builder.return_(builder.tuple()),
        ),
    )
    method(
        builder,
        statements,
        "java_module",
        "landing_parents",
        builder.record(
            entry("key", builder.types_jump_key()),
            entry("parent", builder.call(builder.module_builder.types_option(), builder.types_jump_key())),
        ),
        builder.tuple(),
        builder.sequence(
            target_builder.push(
                builder,
                inner_field(builder, "landing_parents"),
                builder.module_builder.as_(
                    builder.record(
                        entry("key", argument(builder, "key")), entry("parent", argument(builder, "parent"))
                    ),
                    builder.lower(builder.use("java_landing_parent_record_type")),
                ),
            ),
            builder.return_(builder.tuple()),
        ),
    )
    # the class a guard to the landing `key` catches: the landing's class, or its parent's (the chain is at most as
    # long as the parent landings recorded)
    method(
        builder,
        statements,
        "java_module",
        "catch_of",
        builder.types_jump_key(),
        shorthands.string_type,
        body(
            builder,
            builder.let("current", builder.record(entry("value", builder.use("arg")))),
            library.for_range(
                "__catch_loop",
                "__catch_index",
                builder.module_builder.operator_add(
                    builder.field(inner_field(builder, "landing_parents"), "len"), builder.int_of(1)
                ),
                builder.foreach(
                    inner_field(builder, "landing_classes"),
                    "landing_class",
                    builder.if_only(
                        builder.equal(
                            builder.field(builder.use("landing_class"), "key"),
                            builder.field(builder.use("current"), "value"),
                        ),
                        return_method(builder, builder.field(builder.use("landing_class"), "class")),
                    ),
                ),
                builder.let(
                    "next",
                    builder.record(
                        entry("value", builder.option_none(builder.types_jump_key())), entry("hit", library.false())
                    ),
                ),
                builder.foreach(
                    inner_field(builder, "landing_parents"),
                    "landing_parent",
                    builder.if_only(
                        builder.equal(
                            builder.field(builder.use("landing_parent"), "key"),
                            builder.field(builder.use("current"), "value"),
                        ),
                        builder.sequence(
                            builder.module_builder.set(builder.field(builder.use("next"), "hit"), library.true()),
                            builder.module_builder.set(
                                builder.field(builder.use("next"), "value"),
                                builder.field(builder.use("landing_parent"), "parent"),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.not_(builder.field(builder.use("next"), "hit")),
                    builder.module_builder.panic(
                        builder.string("java: an exception destination has no landing recorded")
                    ),
                ),
                builder.match_of(
                    builder.field(builder.use("next"), "value"),
                    "__landing_parent",
                    None,
                    entry(
                        "some",
                        builder.module_builder.set(
                            builder.field(builder.use("current"), "value"), builder.use("__landing_parent")
                        ),
                    ),
                    entry(
                        "none",
                        builder.match_of(
                            inner_field(builder, "exception_class"),
                            "__exception_class",
                            None,
                            entry("some", return_method(builder, builder.use("__exception_class"))),
                            entry(
                                "none",
                                builder.module_builder.panic(
                                    builder.string("java: an exception leaves a function declaring no exception type")
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.module_builder.panic(builder.string("java: the landings' parents form a cycle")),
        ),
    )
    # the function's instructions with every `guard` resolved to a `try_catch` of its destination's class
    method(
        builder,
        statements,
        "java_module",
        "resolve_guards",
        builder.list_type(builder.use("java_instruction_type")),
        builder.list_type(builder.use("java_instruction_type")),
        body(
            builder,
            builder.let("out", instructions_new(builder)),
            builder.foreach(
                builder.use("arg"),
                "__instruction",
                shorthands.match(
                    builder.use("__instruction"),
                    "__group",
                    [
                        (
                            "guard",
                            target_builder.push(
                                builder,
                                builder.use("out"),
                                shorthands.symbolic_instruction(
                                    "try_catch",
                                    start=builder.field(builder.use("__group"), "start"),
                                    end=builder.field(builder.use("__group"), "end"),
                                    handler=builder.field(builder.use("__group"), "handler"),
                                    catch=builder.option_some(
                                        shorthands.string_type,
                                        builder.call_method(
                                            outer(builder), "catch_of", builder.field(builder.use("__group"), "dest")
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ],
                    target_builder.push(builder, builder.use("out"), builder.use("__instruction")),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    target_builder.use_cell_method(builder, statements, "java_module", "java_dependency_cell", "java_dependency_use")
    target_builder.builder_child(builder, statements, "java_module", lambda id_: module_new_statements(builder, id_))
    method(
        builder,
        statements,
        "java_module",
        "needs",
        builder.tuple(),
        object_type(builder, "java_needs"),
        construct(
            builder,
            "java_needs",
            entry("id", inner_field(builder, "id")),
            entry("funcs", inner_field(builder, "funcs")),
            entry("type_units", inner_field(builder, "type_units")),
            entry("uses", inner_field(builder, "uses")),
        ),
    )
    parameters_type = builder.list_type(builder.use("java_parameter_record_type"))
    # `context({params, exc, base})`: the expression context a body compiles in: the parameters bound to the first
    # locals (from `base`: 0 for a static method), the builder as the target, the function's exception type
    method(
        builder,
        statements,
        "java_module",
        "context",
        builder.record(
            entry("parameters", parameters_type),
            entry("exception", builder.call(builder.module_builder.types_option(), eval_type(builder))),
            entry("base", shorthands.int),
            entry("loc", loc_type(builder)),
        ),
        builder.call(builder.module_builder.types_eresult(), builder.types_expr_context()),
        body(
            builder,
            builder.let("vx", builder.call(builder.eval_builtin("eval_context"), builder.tuple())),
            builder.let(
                "java_target_value",
                builder.module_builder.as_(
                    construct(builder, "java_target", entry("module", outer(builder))),
                    builder.module_builder.eval_target(),
                ),
            ),
            builder.let(
                "parameter_context",
                builder.call(
                    builder.eval_builtin("expr_context"),
                    builder.record(
                        entry(
                            "scope",
                            builder.call(
                                builder.eval_builtin("scope"),
                                builder.record(
                                    entry("vx", builder.use("vx")),
                                    entry(
                                        "entries",
                                        builder.map_new(
                                            builder.module_builder.types_constkey(),
                                            builder.module_builder.eval_binding(),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        entry("target", builder.use("java_target_value")),
                        entry("vx", builder.use("vx")),
                        entry("exception_type", argument(builder, "exception")),
                    ),
                ),
            ),
            builder.module_builder.set(
                inner_field(builder, "exception_class"),
                builder.match_of(
                    argument(builder, "exception"),
                    "__element_type",
                    None,
                    entry(
                        "some",
                        builder.option_some(
                            string_type(builder),
                            class_of(builder, builder.use("parameter_context"), builder.use("__element_type")),
                        ),
                    ),
                    entry("none", builder.option_none(string_type(builder))),
                ),
            ),
            builder.let(
                "entries",
                builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_binding()),
            ),
            builder.let("slot", builder.record(entry("value", argument(builder, "base")))),
            target_builder.gather_let(builder, "__parameter_errors"),
            builder.foreach(
                argument(builder, "parameters"),
                "parameter_name",
                builder.module_builder.labeled(
                    "__parameter_body",
                    builder.sequence(
                        builder.let(
                            "parameter_binding",
                            aspect_lookup(
                                builder,
                                builder.use("parameter_context"),
                                builder.field(builder.use("parameter_name"), "type"),
                                builder.module_builder.eval_aspect_initial_bind(),
                            ),
                        ),
                        builder.if_only(
                            builder.not_(builder.field(builder.use("parameter_binding"), "is_some")),
                            target_builder.fail_collect(
                                builder, "__parameter_errors", builder.module_builder.return_label("__parameter_body")
                            )(
                                builder.concatenate(
                                    builder.string("java: "),
                                    type_description(builder, builder.field(builder.use("parameter_name"), "type")),
                                    builder.string(" cannot be a parameter"),
                                )
                            ),
                        ),
                        builder.let("parameter_index", builder.field(builder.use("slot"), "value")),
                        builder.module_builder.set(
                            builder.field(builder.use("slot"), "value"),
                            builder.module_builder.operator_add(
                                builder.field(builder.use("slot"), "value"),
                                width_of(
                                    builder,
                                    builder.use("parameter_context"),
                                    builder.field(builder.use("parameter_name"), "type"),
                                ),
                            ),
                        ),
                        builder.call_method(
                            builder.use("entries"),
                            "put",
                            builder.tuple(
                                builder.field(builder.use("parameter_name"), "name"),
                                target_builder.unwrap_or(
                                    builder,
                                    target_builder.interface_call(
                                        builder,
                                        builder.module_builder.eval_aspect_initial_bind(),
                                        "initial_bind",
                                        builder.field(builder.use("parameter_binding"), "value"),
                                        builder.record(
                                            entry("xx", builder.use("parameter_context")),
                                            entry("loc", argument(builder, "loc")),
                                            entry(
                                                "slot",
                                                construct(
                                                    builder,
                                                    "java_binding",
                                                    entry("index", builder.use("parameter_index")),
                                                    entry("type", builder.field(builder.use("parameter_name"), "type")),
                                                ),
                                            ),
                                        ),
                                    ),
                                    target_builder.fail_collect(
                                        builder,
                                        "__parameter_errors",
                                        builder.module_builder.return_label("__parameter_body"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            target_builder.fail_gathered(
                builder,
                "__parameter_errors",
                target_builder.fail_eresult(builder, builder.types_expr_context(), argument(builder, "loc")),
            ),
            builder.module_builder.set(inner_field(builder, "locals"), builder.field(builder.use("slot"), "value")),
            builder.let(
                "scope",
                builder.call(
                    builder.eval_builtin("scope_nested"),
                    builder.record(
                        entry("xx", builder.use("parameter_context")), entry("entries", builder.use("entries"))
                    ),
                ),
            ),
            builder.return_(
                builder.eresult_ok(
                    builder.types_expr_context(),
                    builder.call(
                        builder.eval_builtin("expr_context"),
                        builder.record(
                            entry("scope", builder.use("scope")),
                            entry("target", builder.use("java_target_value")),
                            entry("vx", builder.use("vx")),
                            entry("exception_type", argument(builder, "exception")),
                        ),
                    ),
                )
            ),
        ),
    )
    method(
        builder,
        statements,
        "java_module",
        "lower",
        builder.record(
            entry("parameters", parameters_type),
            entry("exception", builder.call(builder.module_builder.types_option(), eval_type(builder))),
            entry("base", shorthands.int),
            entry("body", builder.module_builder.types_expr()),
        ),
        eresult_code_value_type(builder),
        body(
            builder,
            builder.let(
                "expression_context",
                target_builder.unwrap_method(
                    builder,
                    builder.call_method(
                        outer(builder),
                        "context",
                        builder.record(
                            entry("parameters", argument(builder, "parameters")),
                            entry("exception", argument(builder, "exception")),
                            entry("base", argument(builder, "base")),
                            entry("loc", builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body"))),
                        ),
                    ),
                    code_value_type(builder),
                ),
            ),
            builder.let(
                "result",
                target_builder.unwrap_code_value_method(
                    builder,
                    builder.call(
                        builder.module_builder.eval_const_eval_function(),
                        builder.record(
                            entry("xx", builder.use("expression_context")), entry("staged", argument(builder, "body"))
                        ),
                    ),
                ),
            ),
            target_builder.function_result_check(
                builder,
                builder.use("expression_context"),
                builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body")),
                builder.use("result"),
                lambda errors: return_method(builder, builder.eresult_errors(code_value_type(builder), errors)),
            ),
            builder.return_(ok_code_value(builder, builder.use("result"))),
        ),
    )
    method(
        builder,
        statements,
        "java_module",
        "typed_parameters",
        builder.record(entry("parameters", builder.list_type(string_type(builder))), entry("type", eval_type(builder))),
        parameters_type,
        builder.sequence(
            builder.let("method_xx", inner_field(builder, "xx", "value")),
            builder.let(
                "parameter_types",
                aspect_call(
                    builder, builder.use("method_xx"), argument(builder, "type"), "aspect_function", "parameters"
                ),
            ),
            builder.let(
                "parameter_records", builder.list_new(builder.lower(builder.use("java_parameter_record_type")))
            ),
            builder.let("parameter_counter", builder.record(entry("value", builder.int_of(0)))),
            builder.foreach(
                argument(builder, "parameters"),
                "parameter_name",
                builder.sequence(
                    target_builder.push(
                        builder,
                        builder.use("parameter_records"),
                        builder.module_builder.as_(
                            builder.record(
                                entry("name", builder.use("parameter_name")),
                                entry(
                                    "type",
                                    builder.call_method(
                                        builder.use("parameter_types"),
                                        "get",
                                        builder.field(builder.use("parameter_counter"), "value"),
                                    ),
                                ),
                            ),
                            builder.lower(builder.use("java_parameter_record_type")),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("parameter_counter"), "value")),
                ),
            ),
            builder.return_(builder.use("parameter_records")),
        ),
    )
    # `function_at({symbol, name, parameters, type, body})`: the function compiled from its staged body into the class
    # `symbol` (a static `call`), a unit of this builder
    method(
        builder,
        statements,
        "java_module",
        "function_at",
        builder.record(
            entry("symbol", string_type(builder)),
            entry("name", string_type(builder)),
            entry("parameters", builder.list_type(string_type(builder))),
            entry("type", eval_type(builder)),
            entry("body", builder.module_builder.types_expr()),
        ),
        eresult_string_type(builder),
        body(
            builder,
            builder.let("function_location", builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body"))),
            builder.let("method_xx", inner_field(builder, "xx", "value")),
            builder.let(
                "parameter_records",
                builder.call_method(
                    outer(builder),
                    "typed_parameters",
                    builder.record(
                        entry("parameters", argument(builder, "parameters")), entry("type", argument(builder, "type"))
                    ),
                ),
            ),
            builder.let(
                "result",
                target_builder.unwrap_method(
                    builder,
                    builder.call_method(
                        outer(builder),
                        "lower",
                        builder.record(
                            entry("parameters", builder.use("parameter_records")),
                            entry(
                                "exception",
                                aspect_call(
                                    builder,
                                    builder.use("method_xx"),
                                    argument(builder, "type"),
                                    "aspect_function",
                                    "throws",
                                ),
                            ),
                            entry("base", builder.int_of(0)),
                            entry("body", argument(builder, "body")),
                        ),
                    ),
                    string_type(builder),
                ),
            ),
            builder.let(
                "return_type",
                aspect_call(
                    builder, builder.use("method_xx"), argument(builder, "type"), "aspect_function", "return_type"
                ),
            ),
            builder.let("out", instructions_new(builder)),
            *_function_return(
                builder,
                shorthands,
                builder.use("method_xx"),
                argument(builder, "name"),
                builder.use("function_location"),
                builder.use("return_type"),
                builder.use("result"),
                builder.use("out"),
                lambda message: return_method(
                    builder, builder.eresult_error(string_type(builder), builder.use("function_location"), message)
                ),
                lambda errors: return_method(builder, builder.eresult_errors(string_type(builder), errors)),
            ),
            target_builder.push(
                builder,
                inner_field(builder, "funcs"),
                unit_of(
                    builder,
                    shorthands,
                    argument(builder, "symbol"),
                    "function",
                    java_method_record(
                        builder,
                        argument(builder, "symbol"),
                        method_descriptor_of(builder, builder.use("method_xx"), argument(builder, "type")),
                        builder.int_of(PUBLIC | STATIC),
                        builder.call_method(outer(builder), "resolve_guards", builder.use("out")),
                        exception_classes(
                            builder,
                            builder.use("method_xx"),
                            aspect_call(
                                builder,
                                builder.use("method_xx"),
                                argument(builder, "type"),
                                "aspect_function",
                                "throws",
                            ),
                        ),
                    ),
                    builder.call_method(outer(builder), "needs", builder.tuple()),
                    builder.use("function_location"),
                ),
            ),
            builder.return_(builder.eresult_ok(string_type(builder), argument(builder, "symbol"))),
        ),
    )
    # `run(body)`: the application's `main`: the body compiled (its `args` in local 0) into the class `Main`
    statements.append(
        builder.method_implementation(
            builder.use("java_module"),
            "run",
            builder.module_builder.types_expr(),
            builder.option_type_some(eresult_code_value_type(builder)),
            builder.module_builder.option_none_type(),
            builder.stage(
                body(
                    builder,
                    builder.let(
                        "result",
                        target_builder.unwrap_code_value_method(
                            builder,
                            builder.call_method(
                                outer(builder),
                                "lower",
                                builder.record(
                                    entry(
                                        "parameters",
                                        builder.list_new(
                                            builder.lower(builder.use("java_parameter_record_type")),
                                            builder.module_builder.as_(
                                                builder.record(
                                                    entry("name", builder.string("arguments")),
                                                    entry(
                                                        "type",
                                                        java_array_type(
                                                            builder,
                                                            java_string_type(builder),
                                                            builder.string("Ljava/lang/String;"),
                                                        ),
                                                    ),
                                                ),
                                                builder.lower(builder.use("java_parameter_record_type")),
                                            ),
                                        ),
                                    ),
                                    entry("exception", builder.option_none(eval_type(builder))),
                                    entry("base", builder.int_of(0)),
                                    entry("body", builder.use("arg")),
                                ),
                            ),
                        ),
                    ),
                    builder.let("out", instructions_new(builder)),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("result"))),
                    builder.if_only(
                        builder.not_(code_value_ended(builder, builder.use("result"))),
                        target_builder.push(builder, builder.use("out"), shorthands.opcode("return")),
                    ),
                    target_builder.push(
                        builder,
                        inner_field(builder, "funcs"),
                        unit_of(
                            builder,
                            shorthands,
                            builder.string("Main"),
                            "class",
                            java_class_record(
                                builder,
                                builder.string("Main"),
                                builder.string(OBJECT),
                                builder.list_new(string_type(builder)),
                                builder.int_of(PUBLIC | ACCESS["super"]),
                                builder.list_new(builder.lower(builder.use("java_field_record_type"))),
                                builder.list_new(
                                    builder.lower(builder.use("java_method_record_type")),
                                    java_method_record(
                                        builder,
                                        builder.string("main"),
                                        builder.string("([Ljava/lang/String;)V"),
                                        builder.int_of(PUBLIC | STATIC),
                                        builder.call_method(outer(builder), "resolve_guards", builder.use("out")),
                                    ),
                                ),
                            ),
                            builder.call_method(outer(builder), "needs", builder.tuple()),
                            builder.call(builder.eval_builtin("expr_loc"), builder.use("arg")),
                        ),
                    ),
                    builder.return_(ok_code_value(builder, builder.use("result"))),
                )
            ),
        )
    )
    # `app(())`: every unit reachable from this builder's needs assembled: the function methods packed into holder
    # classes `Fn$0`, `Fn$1`, ... (each holder's pool bound under POOL_PACK), the class units as they are, every
    # class assembled with the hierarchy of the program's classes; assembly errors are compile errors at the units'
    # locations
    app_type = builder.module_builder.builtin("types", "app")
    entry_type = builder.lower(builder.field(builder.use("jar"), "entry_type"))

    def holder_name(index):
        return builder.concatenate(builder.string("Fn$"), builder.to_string(index))

    def class_entry(symbol, specification, loc_):
        """The statement assembling `spec` into a jar entry named `symbol` (its errors gathered in `__apc`)."""
        return builder.match_eresult(
            host_call_record(
                builder,
                "host_class_bytes",
                entry("spec", specification),
                entry("holders", builder.use("holders")),
                entry("supers", builder.use("supers")),
                entry("loc", loc_),
            ),
            "__unit_errors",
            target_builder.push(
                builder,
                builder.use("entries"),
                builder.call(
                    builder.lower(builder.field(builder.use("jar"), "class_entry")),
                    builder.tuple(symbol, builder.use("__unit_errors")),
                ),
            ),
            builder.foreach(
                builder.use("__unit_errors"),
                "__error",
                builder.push(builder.use("__application_errors"), builder.use("__error")),
            ),
        )

    method(
        builder,
        statements,
        "java_module",
        "app",
        builder.tuple(),
        builder.call(builder.module_builder.types_eresult(), app_type),
        body(
            builder,
            *target_builder.render_gather(builder, "java_needs", "java_unit", app_type),
            builder.let("function_symbols", builder.list_new(shorthands.string_type)),
            builder.let("function_methods", builder.list_new(builder.lower(builder.use("java_method_record_type")))),
            builder.let("function_locations", builder.list_new(loc_type(builder))),
            builder.let("class_units", builder.list_new(lowered_object_type(builder, "java_unit"))),
            builder.let("jar_records", builder.list_new(jar_record_type(builder))),
            builder.foreach(
                builder.use("units"),
                "type_unit_entry",
                shorthands.match(
                    builder.call_method(builder.use("type_unit_entry"), "spec", builder.tuple()),
                    "__spec",
                    [
                        (
                            "function",
                            builder.sequence(
                                target_builder.push(
                                    builder,
                                    builder.use("function_symbols"),
                                    builder.call_method(builder.use("type_unit_entry"), "symbol", builder.tuple()),
                                ),
                                target_builder.push(
                                    builder,
                                    builder.use("function_methods"),
                                    builder.field(builder.use("__spec"), "method"),
                                ),
                                target_builder.push(
                                    builder,
                                    builder.use("function_locations"),
                                    builder.call_method(builder.use("type_unit_entry"), "loc", builder.tuple()),
                                ),
                            ),
                        ),
                        (
                            "class",
                            target_builder.push(builder, builder.use("class_units"), builder.use("type_unit_entry")),
                        ),
                        (
                            "jar",
                            target_builder.push(
                                builder,
                                builder.use("jar_records"),
                                builder.record(
                                    entry(
                                        "jar",
                                        target_builder.value_object(
                                            builder, "type_jar", builder.field(builder.use("__spec"), "jar")
                                        ),
                                    ),
                                    entry(
                                        "loc",
                                        builder.call_method(builder.use("type_unit_entry"), "loc", builder.tuple()),
                                    ),
                                ),
                            ),
                        ),
                    ],
                    None,
                ),
            ),
            # pack: holder index per function method
            builder.let("holders", builder.map_new(shorthands.string_type, shorthands.string_type)),
            builder.let("holder_indices", builder.list_new(shorthands.int)),
            builder.let(
                "holder_state",
                builder.record(
                    entry("index", builder.int_of(0)),
                    entry("sum", builder.int_of(0)),
                    entry("count", builder.int_of(0)),
                ),
            ),
            library.for_range(
                "__pool_loop",
                "__method_index",
                builder.field(builder.use("function_methods"), "len"),
                builder.let(
                    "__pool_bound",
                    host_call(
                        builder,
                        "host_pool_bound",
                        shorthands.get(builder.use("function_methods"), builder.use("__method_index")),
                    ),
                ),
                builder.if_only(
                    target_builder.and_bool(
                        builder,
                        shorthands.greater(builder.field(builder.use("holder_state"), "count"), builder.int_of(0)),
                        shorthands.greater(
                            builder.module_builder.operator_add(
                                builder.field(builder.use("holder_state"), "sum"), builder.use("__pool_bound")
                            ),
                            builder.int_of(POOL_PACK),
                        ),
                    ),
                    builder.sequence(
                        builder.increment(builder.field(builder.use("holder_state"), "index")),
                        builder.module_builder.set(
                            builder.field(builder.use("holder_state"), "sum"), builder.int_of(0)
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("holder_state"), "count"), builder.int_of(0)
                        ),
                    ),
                ),
                builder.call_method(
                    builder.use("holders"),
                    "put",
                    builder.tuple(
                        shorthands.get(builder.use("function_symbols"), builder.use("__method_index")),
                        holder_name(builder.field(builder.use("holder_state"), "index")),
                    ),
                ),
                target_builder.push(
                    builder, builder.use("holder_indices"), builder.field(builder.use("holder_state"), "index")
                ),
                builder.module_builder.set(
                    builder.field(builder.use("holder_state"), "sum"),
                    builder.module_builder.operator_add(
                        builder.field(builder.use("holder_state"), "sum"), builder.use("__pool_bound")
                    ),
                ),
                builder.increment(builder.field(builder.use("holder_state"), "count")),
            ),
            builder.let(
                "holder_count",
                builder.if_else(
                    builder.equal(builder.field(builder.use("function_methods"), "len"), builder.int_of(0)),
                    builder.int_of(0),
                    builder.module_builder.operator_add(
                        builder.field(builder.use("holder_state"), "index"), builder.int_of(1)
                    ),
                ),
            ),
            # the hierarchy: every class unit's superclass, every holder's (Object)
            builder.let("supers", builder.map_new(shorthands.string_type, shorthands.string_type)),
            builder.foreach(
                builder.use("class_units"),
                "type_unit_entry",
                shorthands.match(
                    builder.call_method(builder.use("type_unit_entry"), "spec", builder.tuple()),
                    "__spec",
                    [
                        (
                            "class",
                            builder.call_method(
                                builder.use("supers"),
                                "put",
                                builder.tuple(
                                    builder.field(builder.use("__spec"), "class", "name"),
                                    builder.field(builder.use("__spec"), "class", "super_name"),
                                ),
                            ),
                        )
                    ],
                    builder.sequence(),
                ),
            ),
            builder.foreach(
                builder.use("jar_records"),
                "__jar_record",
                builder.foreach(
                    builder.call_method(builder.field(builder.use("__jar_record"), "jar"), "supers", builder.tuple()),
                    "__super",
                    builder.call_method(
                        builder.use("supers"),
                        "put",
                        builder.tuple(
                            builder.field(builder.use("__super"), "key"), builder.field(builder.use("__super"), "value")
                        ),
                    ),
                ),
            ),
            library.for_range(
                "__holder_hash_loop",
                "__holder_index",
                builder.use("holder_count"),
                builder.call_method(
                    builder.use("supers"),
                    "put",
                    builder.tuple(holder_name(builder.use("__holder_index")), builder.string(OBJECT)),
                ),
            ),
            target_builder.gather_let(builder, "__application_errors"),
            builder.let("entries", builder.list_new(entry_type)),
            builder.foreach(
                builder.use("class_units"),
                "type_unit_entry",
                shorthands.match(
                    builder.call_method(builder.use("type_unit_entry"), "spec", builder.tuple()),
                    "__spec",
                    [
                        (
                            "class",
                            class_entry(
                                builder.call_method(builder.use("type_unit_entry"), "symbol", builder.tuple()),
                                builder.field(builder.use("__spec"), "class"),
                                builder.call_method(builder.use("type_unit_entry"), "loc", builder.tuple()),
                            ),
                        )
                    ],
                    builder.sequence(),
                ),
            ),
            library.for_range(
                "__holder_loop",
                "__holder_index",
                builder.use("holder_count"),
                builder.let(
                    "__holder_methods", builder.list_new(builder.lower(builder.use("java_method_record_type")))
                ),
                builder.let(
                    "__holder_location", builder.record(entry("value", builder.option_none(loc_type(builder))))
                ),
                library.for_range(
                    "__holder_method_loop",
                    "__method_index",
                    builder.field(builder.use("function_methods"), "len"),
                    builder.if_only(
                        builder.equal(
                            shorthands.get(builder.use("holder_indices"), builder.use("__method_index")),
                            builder.use("__holder_index"),
                        ),
                        builder.sequence(
                            target_builder.push(
                                builder,
                                builder.use("__holder_methods"),
                                shorthands.get(builder.use("function_methods"), builder.use("__method_index")),
                            ),
                            builder.if_only(
                                builder.not_(builder.field(builder.use("__holder_location"), "value", "is_some")),
                                builder.module_builder.set(
                                    builder.field(builder.use("__holder_location"), "value"),
                                    builder.option_some(
                                        loc_type(builder),
                                        shorthands.get(
                                            builder.use("function_locations"), builder.use("__method_index")
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                class_entry(
                    holder_name(builder.use("__holder_index")),
                    java_class_record(
                        builder,
                        holder_name(builder.use("__holder_index")),
                        builder.string(OBJECT),
                        builder.list_new(string_type(builder)),
                        builder.int_of(PUBLIC | ACCESS["super"]),
                        builder.list_new(builder.lower(builder.use("java_field_record_type"))),
                        builder.use("__holder_methods"),
                    ),
                    builder.field(builder.use("__holder_location"), "value", "value"),
                ),
            ),
            *fat_jar_statements(
                builder, shorthands, builder.use("jar_records"), builder.use("entries"), "__application_errors"
            ),
            target_builder.fail_gathered(
                builder,
                "__application_errors",
                target_builder.Fail(
                    None, lambda errors: return_method(builder, builder.eresult_errors(app_type, errors)), True
                ),
            ),
            builder.return_(
                builder.eresult_ok(
                    app_type,
                    builder.module_builder.try_catch_finally(
                        builder.call(
                            builder.lower(builder.field(builder.use("jar"), "app")),
                            builder.module_builder.as_(
                                builder.record(
                                    entry("main_class", builder.string("Main")),
                                    entry("entries", builder.use("entries")),
                                ),
                                builder.lower(builder.field(builder.use("jar"), "arguments_type")),
                            ),
                        ),
                        (
                            "__error",
                            builder.lower(builder.field(builder.use("class_file"), "error_type")),
                            builder.module_builder.panic(
                                builder.concatenate(
                                    builder.string("java: the jar failed to encode: "),
                                    builder.call(
                                        builder.lower(builder.field(builder.use("inarybay_dynamic"), "error", "text")),
                                        builder.use("__error"),
                                    ),
                                )
                            ),
                        ),
                        None,
                    ),
                )
            ),
        ),
    )


# The module of the target's types, hooks and host functions (`module(builder, "types")`): the target module imports it
# as `inner_level` and builds the host-facing surface over it.
TYPES_FILE = "java_types.atz"


def module(builder, part="target"):
    """The target module (`part` "target", java.atz), or the module of its types (`part` "types", `TYPES_FILE`)."""
    statements = []
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, statements)
    statements.append(builder.let("errs", builder.import_local("errs", errs.FILE)))
    statements.append(builder.let("class_file", builder.import_local("class_file", class_file.FILE)))
    statements.append(builder.let("assembler", builder.import_local("assembler", assembler.FILE)))
    statements.append(builder.let("jar", builder.import_local("jar", jar_module.FILE)))
    statements.append(builder.let("zip_reader", builder.import_local("zip_reader", zip_reader.FILE)))
    statements.append(builder.let("inarybay_dynamic", builder.import_local("inarybay_dynamic", "inarybay_dynamic.atz")))
    statements.append(builder.let("definer", builder.define()))
    statements.append(builder.option_type_let())
    library = Library(builder, "java", "java")
    shorthands = JavaShorthands(builder, library)
    records(builder, library, shorthands, statements)
    # the record types, bound for bodies (`<name>_record_type`)
    for name in [
        "java_field",
        "java_method",
        "java_class",
        "java_slot",
        "java_label",
        "java_parameter",
        "java_landing_class",
        "java_landing_parent",
        "unit_spec_class",
        "unit_spec_function",
    ]:
        statements.append(builder.let(name + "_record_type", library.record_type(name)))
    objects(builder, library, shorthands, statements)
    jar_objects(builder, statements, shorthands)
    statements.append(
        builder.let("target_object_type", object_type(builder, "java_target"))
    )  # the target's type, named for target_builder's shared helpers
    host_functions(builder, library, shorthands, statements)
    define_types(builder, statements, shorthands)
    define_declarations(builder, statements, shorthands)
    define_jar(builder, statements, shorthands)
    target_implementation(builder, statements, shorthands)
    module_methods(builder, statements, shorthands)
    definition_functions(builder, statements, shorthands)
    jar_functions(builder, statements, shorthands)
    statements.append(builder.let("java_function", builder.define_function(builder.use("definer"), "java")))
    statements.append(
        builder.function_implementation(
            builder.use("java_function"),
            builder.tuple(),
            builder.option_type_some(object_type(builder, "java_module")),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    *module_new_statements(builder, target_builder.fresh_unique(builder)),
                    builder.return_(builder.use("new_module")),
                )
            ),
        )
    )
    statements.append(builder.finish(builder.use("definer")))
    inner_exports = [
        entry("new", builder.field(builder.use("java_function"), "func")),
        entry("module_type", object_type(builder, "java_module")),
    ]
    for _, object_name in TYPE_EXPORTS:
        inner_exports.append(entry(object_name + "_new", builder.field(builder.use(object_name), "new")))
    for object_name in ["java_throw", "java_panic"]:
        inner_exports.append(entry(object_name + "_new", builder.field(builder.use(object_name), "new")))
    for kind in DEFINITION_KINDS + JAR_KINDS:
        inner_exports.append(entry(kind, builder.field(builder.use(kind + "_definition"), "func")))
    for _, host_name in DEPENDENCY_FUNCTIONS:
        inner_exports.append(entry(host_name, builder.use(host_name)))
    for name in HOST_FUNCTIONS:
        inner_exports.append(entry(name, builder.use(name)))
    for name, path in JAR_ERROR:
        inner_exports.append(entry(name, builder.field(builder.use("zip_reader"), *path)))
    statements.append(builder.return_(builder.record(*inner_exports)))
    if part == "types":
        return statements

    # the host-facing level: the types instantiated, the module object
    host_statements = []
    host_statements.append(builder.let("inner_level", builder.import_local("inner_level", TYPES_FILE)))
    exported = []
    for name, object_name in TYPE_EXPORTS:
        exported.append(name)
        host_statements.append(
            builder.let(
                name,
                builder.module_builder.as_(
                    builder.call(builder.field(builder.use("inner_level"), object_name + "_new"), builder.tuple()),
                    eval_type(builder),
                ),
            )
        )
    for name, object_name in [("throw", "java_throw"), ("panic", "java_panic")]:
        exported.append(name)
        host_statements.append(
            builder.let(
                name,
                target_builder.lower_wrapper(
                    builder,
                    builder.call(builder.field(builder.use("inner_level"), object_name + "_new"), builder.tuple()),
                ),
            )
        )
    for kind in DEFINITION_KINDS + JAR_KINDS:
        exported.append(kind)
        host_statements.append(builder.let(kind, builder.field(builder.use("inner_level"), kind)))
    for name, host_name in DEPENDENCY_FUNCTIONS:
        exported.append(name)
        host_statements.append(builder.let(name, builder.field(builder.use("inner_level"), host_name)))
    for name in HOST_FUNCTIONS + [name for name, _ in JAR_ERROR]:
        exported.append(name)
        host_statements.append(builder.let(name, builder.field(builder.use("inner_level"), name)))
    host_statements.append(builder.let("definer", builder.define()))
    host_statements.append(builder.option_type_let())
    host_statements.append(builder.let("module_object", builder.define_object(builder.use("definer"), "java module")))
    host_statements.append(
        builder.object_implementation(
            builder.use("module_object"),
            builder.record(entry("module", builder.field(builder.use("inner_level"), "module_type"))),
        )
    )
    host_statements.append(
        builder.method_implementation(
            builder.use("module_object"),
            "run",
            builder.module_builder.types_expr(),
            builder.option_type_some(eresult_code_value_type(builder)),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "module"), "run", builder.use("arg"))),
        )
    )
    host_statements.append(
        builder.method_implementation(
            builder.use("module_object"),
            "app",
            builder.tuple(),
            builder.option_type_some(
                builder.call(builder.module_builder.types_eresult(), builder.module_builder.builtin("types", "app"))
            ),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "module"), "app", builder.tuple())),
        )
    )
    host_statements.append(
        builder.method_implementation(
            builder.use("module_object"),
            "module",
            builder.tuple(),
            builder.option_type_some(builder.field(builder.use("inner_level"), "module_type")),
            builder.module_builder.option_none_type(),
            builder.stage(inner_field(builder, "module")),
        )
    )
    host_statements.append(builder.let("java_function", builder.define_function(builder.use("definer"), "java")))
    host_statements.append(
        builder.function_implementation(
            builder.use("java_function"),
            builder.tuple(),
            builder.option_type_some(builder.field(builder.use("module_object"), "type")),
            builder.module_builder.option_none_type(),
            builder.stage(
                construct_with(
                    builder,
                    "module_object",
                    builder.record(
                        entry(
                            "module",
                            builder.call(builder.field(builder.lower_use("inner_level"), "new"), builder.tuple()),
                        )
                    ),
                )
            ),
        )
    )
    host_statements.append(builder.finish(builder.use("definer")))
    host_exports = [
        entry("new", builder.field(builder.use("java_function"), "func")),
        entry("module_type", builder.field(builder.use("module_object"), "type")),
    ]
    for name in exported:
        host_exports.append(entry(name, builder.use(name)))
    host_statements.append(builder.return_(builder.record(*host_exports)))

    top = [builder.let("host_level", builder.lower(builder.module_builder.sequence(host_statements)))]
    exports = [
        entry(name, builder.field(builder.use("host_level"), name)) for name in ["new", "module_type"] + exported
    ]
    top.append(builder.return_(builder.record(*exports)))
    return top
