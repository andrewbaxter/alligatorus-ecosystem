"""java.atz: the java target: an output target compiling to JVM class files through jvm_asm.atz, packed as an executable
jar (jvm_jar.atz). Structured as js_es2020.atz: every value has one JVM type, declarations are the target's own classes,
function dependencies are static methods in classes of their own, and the application gathers the classes it reaches
(docs/java-target.md).

Types: `byte`, `short`, `char`, `int`, `long`, `float`, `double`, `bool`, `string`, `unit`, `void` (java_types.py),
`fn{parameters, ret}` / `fn_throws{parameters, ret, throws}` (method handles), `array{element}`. Declarations
(java_declarations.py): `record{fields}`, `record_declare{name}` / `record_implementation{rec, fields}` (a final class
with a named public field per key, a canonical constructor, `equals`/`hashCode`/`toString` through `ObjectMethods`),
`exception_declare{name}` / `exception_implementation{exc, fields}` (the same extending `java/lang/Exception`),
`tagged_declare{name}` / `tagged_impl{ty, variants}` and `variant{ty, key}` (an abstract class with a final subclass per
variant holding `value`: unions and options), `object{name}` / `members{object, methods, fields}` (an interface) and
`method_reference{object, name}`, `impl{name, object, inner, methods}` / `impl_new{ty}` (an implementation class over an
`inner` field, each method an instance method), `host_class{name}` / `host_interface{name}` (JDK types whose `members`
declares methods and instance fields) and `host_new{cls, params}` (a JDK constructor), `static_fn{owner, name, ty}` (a
static method of a class), `static_iface_fn{owner, name, ty}` (a static method declared on an interface: its
`invokestatic` and method handle hold an `InterfaceMethodref`) and `static_field{owner, name, ty}` (JDK statics),
`func_declare{name, params, ty}` / `func_impl{dep, body}` (a function dependency, a static method packed into a holder
class), `array_new`, `null_of`, `is`, `cast`, `throw` and `panic`.

`java.new(())` -> a module `m`: `m.run(staged)` compiles the body as the application's `main`; `m.app(())` gathers the
units the body reaches (transitively through the dependencies and declared types it uses), packs the function methods
into holder classes, assembles every class and yields the `builtins.app` of the jar (docs/java-target.md)."""

from .. import target_builder
from ..compress import zip_read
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
from . import asm as assembler
from . import classfile as class_file
from . import jar as jar_module
from .asm_tables import ACCESS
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
    "fn",
    "fn_throws",
    "record",
    "record_declare",
    "record_implementation",
    "exception_declare",
    "exception_implementation",
    "tagged_declare",
    "tagged_impl",
    "variant",
    "object",
    "host_class",
    "host_interface",
    "host_new",
    "members",
    "method_reference",
    "impl",
    "implementation_new",
    "static_fn",
    "static_iface_fn",
    "static_field",
    "array",
    "array_new",
    "null_of",
    "is",
    "cast",
]
DEPENDENCY_FUNCTIONS = [("func_declare", "c_function_declare"), ("func_impl", "c_function_implementation")]
HOST_FUNCTIONS = ["jar"]
# zip_read's error type and text, exported for the callers of `jar` (a malformed archive throws it)
JAR_ERROR = [("jar_error", ("error", "type")), ("jar_error_text", ("error", "text"))]
TYPE_EXPORTS = [(d, obj) for obj, d, *_ in NUMERIC] + [
    ("bool", "vt_bool"),
    ("string", "vt_string"),
    ("void", "vt_void"),
    ("unit", "vt_unit"),
]


def _canonical(builder, keyed, label):
    """Statements binding `keys` (canonical order) and `elems` over the host map `keyed` (constkey -> type), `descs`,
    the elements' descriptors, `names`, the keys' field names, and `ctor`, the canonical constructor's descriptor."""
    return [
        builder.let("__ks", builder.list_new(builder.module_builder.types_constkey())),
        builder.foreach(
            keyed,
            "__entry",
            target_builder.push(builder, builder.use("__ks"), builder.field(builder.use("__entry"), "key")),
        ),
        builder.let("keys", builder.call(builder.eval_builtin("constkeys_canonical"), builder.use("__ks"))),
        builder.let("elems", builder.list_new(eval_type(builder))),
        builder.let("descs", builder.list_new(string_type(builder))),
        builder.let("names", builder.list_new(string_type(builder))),
        builder.foreach(
            builder.use("keys"),
            "__k",
            builder.sequence(
                builder.let("__t", builder.call_method(keyed, "get", builder.use("__k"))),
                builder.if_only(
                    builder.not_(has_aspect(builder, xx(builder), builder.use("__t"), "vtype_m")),
                    return_method(
                        builder,
                        target_builder.error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string(label + ": members must be java types, not "),
                                type_description(builder, builder.use("__t")),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    has_aspect(builder, xx(builder), builder.use("__t"), "vvoid_m"),
                    return_method(
                        builder,
                        target_builder.error_code_value(builder, loc(builder), label + ": void is not a member type"),
                    ),
                ),
                target_builder.push(builder, builder.use("elems"), builder.use("__t")),
                target_builder.push(
                    builder, builder.use("descs"), descriptor_of(builder, xx(builder), builder.use("__t"))
                ),
                target_builder.push(
                    builder, builder.use("names"), host_call(builder, "host_field_name", builder.use("__k"))
                ),
            ),
        ),
        builder.let("ctor", constructor_descriptor(builder, builder.use("descs"))),
    ]


def definition_functions(builder, statements, shorthands):
    """`java.<kind>` for DEF_KINDS: const functions over a record of constants."""
    label = "java "

    def define(kind, specification, *body_statements):
        target_builder.const_function(
            builder,
            statements,
            kind + "_b",
            TARGET + "." + kind,
            body(
                builder,
                *target_builder.const_argument(
                    builder, label + kind, argument(builder, "argument"), specification, "df"
                ),
                *body_statements,
            ),
        )

    def specification_field(field_name):
        return builder.field(builder.use("df"), field_name)

    type_members = lambda: [  # noqa: E731
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), builder.use("__pt"), "vtype_m")),
            return_method(
                builder,
                target_builder.error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("java fn: parameters must be java types, not "),
                        type_description(builder, builder.use("__pt")),
                    ),
                ),
            ),
        ),
        builder.if_only(
            has_aspect(builder, xx(builder), builder.use("__pt"), "vvoid_m"),
            return_method(
                builder, target_builder.error_code_value(builder, loc(builder), "java fn: void is not a parameter type")
            ),
        ),
    ]
    for kind, with_throws in [("fn", False), ("fn_throws", True)]:
        fields = [("parameters", ("tuple", "type", eval_type(builder))), ("ret", "type")] + (
            [("throws", "type")] if with_throws else []
        )
        define(
            kind,
            ("record", fields),
            builder.foreach(specification_field("parameters"), "__pt", builder.sequence(*type_members())),
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), specification_field("ret"), "vtype_m")),
                return_method(
                    builder,
                    target_builder.error_code_value(
                        builder,
                        loc(builder),
                        builder.concatenate(
                            builder.string("java fn: ret must be a java type, not "),
                            type_description(builder, specification_field("ret")),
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
                                builder, loc(builder), "java fn_throws: throws must be a class or exception type"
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
                                specification_field("ret"),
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
        *_canonical(builder, builder.use("df"), "java record"),
        builder.let("__id", target_builder.fresh_unique(builder)),
        builder.let("__sym", target_builder.symbol_of(builder, builder.string("R"), builder.use("__id"), "$")),
        return_type_object(
            builder,
            construct(
                builder,
                "vt_rec",
                entry("id", builder.use("__id")),
                entry("sym", builder.use("__sym")),
                entry("named", builder.option_none(string_type(builder))),
                entry("impl", builder.not_(target_builder.bool_false(builder))),
                entry("keys", builder.use("keys")),
                entry("elems", builder.use("elems")),
                entry("names", builder.use("names")),
                entry("super_name", builder.string(OBJECT)),
                entry("ctor", builder.use("ctor")),
                entry(
                    "unit",
                    builder.option_some(
                        lowered_object_type(builder, "vunit"),
                        record_unit(
                            builder,
                            shorthands,
                            builder.use("__sym"),
                            OBJECT,
                            builder.use("names"),
                            builder.use("elems"),
                            builder.use("descs"),
                        ),
                    ),
                ),
            ),
        ),
    )
    for kind, super_name, what in [("record", OBJECT, "rec"), ("exception", EXCEPTION, "exc")]:
        define(
            kind + "_declare",
            ("record", [("name", "string")]),
            builder.let("__id", target_builder.fresh_unique(builder)),
            return_type_object(
                builder,
                construct(
                    builder,
                    "vt_rec",
                    entry("id", builder.use("__id")),
                    entry(
                        "sym", target_builder.symbol_of(builder, specification_field("name"), builder.use("__id"), "$")
                    ),
                    entry("named", builder.option_some(string_type(builder), specification_field("name"))),
                    entry("impl", target_builder.bool_false(builder)),
                    entry("keys", builder.list_new(builder.module_builder.types_constkey())),
                    entry("elems", builder.list_new(eval_type(builder))),
                    entry("names", builder.list_new(string_type(builder))),
                    entry("super_name", builder.string(super_name)),
                    entry("ctor", builder.string("()V")),
                    entry("unit", builder.option_none(lowered_object_type(builder, "vunit"))),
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
                        has_aspect(builder, xx(builder), specification_field(what), "vrec_m"),
                        builder.equal(
                            aspect_call(builder, xx(builder), specification_field(what), "vrec_m", "super_name"),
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
            builder.let("__rt", reinterpret(builder, specification_field(what), "vt_rec")),
            builder.call_method(
                builder.use("__rt"),
                "set_fields",
                builder.record(
                    entry("keys", builder.use("keys")),
                    entry("elems", builder.use("elems")),
                    entry("names", builder.use("names")),
                    entry("ctor", builder.use("ctor")),
                    entry(
                        "unit",
                        record_unit(
                            builder,
                            shorthands,
                            builder.call_method(builder.use("__rt"), "sym", builder.tuple()),
                            super_name,
                            builder.use("names"),
                            builder.use("elems"),
                            builder.use("descs"),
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
                "vt_tagged",
                entry("id", builder.use("__id")),
                entry("sym", target_builder.symbol_of(builder, specification_field("name"), builder.use("__id"), "$")),
                entry("named", builder.option_some(string_type(builder), specification_field("name"))),
                entry("impl", target_builder.bool_false(builder)),
                entry(
                    "variants",
                    builder.list_new(
                        builder.record(
                            entry("key", builder.module_builder.types_constkey()), entry("ty", eval_type(builder))
                        )
                    ),
                ),
                entry("unit", builder.option_none(lowered_object_type(builder, "vunit"))),
                entry("vunits", builder.list_new(lowered_object_type(builder, "vunit"))),
            ),
        ),
    )
    define(
        "tagged_impl",
        ("record", [("ty", "type"), ("variants", ("keyed", "type"))]),
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), specification_field("ty"), "vtagged_m")),
            return_method(
                builder,
                target_builder.error_code_value(
                    builder, loc(builder), "java tagged_impl: ty must be a java.tagged_declare type"
                ),
            ),
        ),
        *_canonical(builder, specification_field("variants"), "java tagged_impl"),
        builder.let(
            "__vs",
            builder.list_new(
                builder.record(entry("key", builder.module_builder.types_constkey()), entry("ty", eval_type(builder)))
            ),
        ),
        target_builder.zip_lists(
            builder,
            builder.use("keys"),
            builder.use("elems"),
            "__vk",
            "__vt",
            eval_type(builder),
            target_builder.push(
                builder,
                builder.use("__vs"),
                builder.record(entry("key", builder.use("__vk")), entry("ty", builder.use("__vt"))),
            ),
        ),
        builder.let("__tt", reinterpret(builder, specification_field("ty"), "vt_tagged")),
        builder.call_method(
            builder.use("__tt"),
            "set_variants",
            builder.record(
                entry("variants", builder.use("__vs")),
                entry(
                    "unit",
                    tagged_unit(
                        builder,
                        shorthands,
                        builder.call_method(builder.use("__tt"), "sym", builder.tuple()),
                        builder.use("keys"),
                    ),
                ),
                entry(
                    "vunits",
                    variant_units(
                        builder,
                        shorthands,
                        builder.call_method(builder.use("__tt"), "sym", builder.tuple()),
                        builder.use("keys"),
                        builder.use("elems"),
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
        ("record", [("ty", "type"), ("key", "key")]),
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), specification_field("ty"), "vtagged_m")),
            return_method(
                builder,
                target_builder.error_code_value(builder, loc(builder), "java variant: ty must be a tagged union type"),
            ),
        ),
        builder.let(
            "__vs",
            builder.call_method(
                reinterpret(builder, specification_field("ty"), "vt_tagged"), "variants", builder.tuple()
            ),
        ),
        builder.let("__ix", builder.record(entry("v", builder.int_of(-1)))),
        count_let(builder, "__vi"),
        builder.foreach(
            builder.use("__vs"),
            "__v",
            builder.sequence(
                builder.if_only(
                    builder.equal(builder.field(builder.use("__v"), "key"), specification_field("key")),
                    builder.module_builder.set(
                        builder.field(builder.use("__ix"), "v"), builder.field(builder.use("__vi"), "value")
                    ),
                ),
                builder.increment(builder.field(builder.use("__vi"), "value")),
            ),
        ),
        builder.if_only(
            builder.module_builder.operator_lt(builder.field(builder.use("__ix"), "v"), builder.int_of(0)),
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
                "vt_variant",
                entry("ty", specification_field("ty")),
                entry("key", specification_field("key")),
                entry("index", builder.field(builder.use("__ix"), "v")),
                entry(
                    "payload",
                    builder.field(
                        builder.call_method(builder.use("__vs"), "get", builder.field(builder.use("__ix"), "v")), "ty"
                    ),
                ),
            ),
        ),
    )
    # interfaces and host classes
    member_record_type = builder.record(
        entry("key", builder.module_builder.types_constkey()),
        entry("name", string_type(builder)),
        entry("ty", eval_type(builder)),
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
                    "vt_obj",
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
                        "itf",
                        builder.module_builder.as_(builder.boolean(is_interface), target_builder.bool_type(builder)),
                    ),
                    entry("methods", builder.list_new(member_record_type)),
                    entry("fields", builder.list_new(member_record_type)),
                    entry("unit", builder.option_none(lowered_object_type(builder, "vunit"))),
                ),
            ),
        )
    define(
        "members",
        ("record", [("object", "type"), ("methods", ("map", "type")), ("fields", ("map", "type"))]),
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), specification_field("object"), "vobj_m")),
            return_method(
                builder,
                target_builder.error_code_value(
                    builder, loc(builder), "java members: object must be a java.object or host type"
                ),
            ),
        ),
        builder.let("__oo", reinterpret(builder, specification_field("object"), "vt_obj")),
        builder.let("__ms", builder.list_new(member_record_type)),
        builder.let("__fs", builder.list_new(member_record_type)),
        builder.foreach(
            specification_field("fields"),
            "__fen",
            builder.sequence(
                builder.if_only(
                    builder.not_(builder.call_method(builder.use("__oo"), "host", builder.tuple())),
                    return_method(
                        builder,
                        target_builder.error_code_value(
                            builder, loc(builder), "java members: a java.object interface has no fields"
                        ),
                    ),
                ),
                builder.if_only(
                    builder.not_(
                        has_aspect(builder, xx(builder), builder.field(builder.use("__fen"), "value"), "vtype_m")
                    ),
                    return_method(
                        builder,
                        target_builder.error_code_value(
                            builder, loc(builder), "java members: fields must be java types"
                        ),
                    ),
                ),
                builder.if_only(
                    has_aspect(builder, xx(builder), builder.field(builder.use("__fen"), "value"), "vvoid_m"),
                    return_method(
                        builder,
                        target_builder.error_code_value(
                            builder, loc(builder), "java members: void is not a field type"
                        ),
                    ),
                ),
                target_builder.push(
                    builder,
                    builder.use("__fs"),
                    builder.record(
                        entry(
                            "key",
                            builder.module_builder.as_(
                                builder.field(builder.use("__fen"), "key"), builder.module_builder.types_constkey()
                            ),
                        ),
                        entry("name", builder.field(builder.use("__fen"), "key")),
                        entry("ty", builder.field(builder.use("__fen"), "value")),
                    ),
                ),
            ),
        ),
        builder.let("__vms", builder.list_new(builder.lower(builder.use("vmethod_r_t")))),
        builder.foreach(
            specification_field("methods"),
            "__men",
            builder.sequence(
                builder.let("__mn", builder.field(builder.use("__men"), "key")),
                builder.let("__mt", builder.field(builder.use("__men"), "value")),
                builder.if_only(
                    builder.not_(has_aspect(builder, xx(builder), builder.use("__mt"), "vfn_m")),
                    return_method(
                        builder,
                        target_builder.error_code_value(
                            builder, loc(builder), "java members: methods must be java.fn types"
                        ),
                    ),
                ),
                target_builder.push(
                    builder,
                    builder.use("__ms"),
                    builder.record(
                        entry(
                            "key",
                            builder.module_builder.as_(builder.use("__mn"), builder.module_builder.types_constkey()),
                        ),
                        entry("name", builder.use("__mn")),
                        entry("ty", builder.use("__mt")),
                    ),
                ),
                target_builder.push(
                    builder,
                    builder.use("__vms"),
                    java_method_record(
                        builder,
                        builder.use("__mn"),
                        method_descriptor_of(builder, xx(builder), builder.use("__mt")),
                        builder.int_of(PUBLIC | ACCESS["abstract"]),
                        instructions_new(builder),
                        exception_classes(
                            builder,
                            xx(builder),
                            aspect_call(builder, xx(builder), builder.use("__mt"), "vfn_m", "throws"),
                        ),
                    ),
                ),
            ),
        ),
        builder.call_method(
            builder.use("__oo"),
            "set_members",
            builder.record(
                entry("methods", builder.use("__ms")),
                entry("fields", builder.use("__fs")),
                entry(
                    "unit",
                    builder.if_else(
                        builder.call_method(builder.use("__oo"), "host", builder.tuple()),
                        builder.option_none(lowered_object_type(builder, "vunit")),
                        builder.option_some(
                            lowered_object_type(builder, "vunit"),
                            unit_of(
                                builder,
                                shorthands,
                                builder.call_method(builder.use("__oo"), "name", builder.tuple()),
                                "cls",
                                java_class_record(
                                    builder,
                                    builder.call_method(builder.use("__oo"), "name", builder.tuple()),
                                    builder.string(OBJECT),
                                    builder.list_new(string_type(builder)),
                                    builder.int_of(PUBLIC | ACCESS["interface"] | ACCESS["abstract"]),
                                    builder.list_new(builder.lower(builder.use("vfield_r_t"))),
                                    builder.use("__vms"),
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
            builder.not_(has_aspect(builder, xx(builder), specification_field("object"), "vobj_m")),
            return_method(
                builder,
                target_builder.error_code_value(
                    builder, loc(builder), "java method_reference: object must be a java.object type"
                ),
            ),
        ),
        builder.let("__oo", reinterpret(builder, specification_field("object"), "vt_obj")),
        builder.let("__sig", builder.record(entry("v", builder.option_none(eval_type(builder))))),
        builder.foreach(
            builder.call_method(builder.use("__oo"), "methods", builder.tuple()),
            "__m",
            builder.if_only(
                builder.equal(builder.field(builder.use("__m"), "name"), specification_field("name")),
                builder.module_builder.set(
                    builder.field(builder.use("__sig"), "v"),
                    builder.option_some(eval_type(builder), builder.field(builder.use("__m"), "ty")),
                ),
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use("__sig"), "v", "is_some")),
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
                "vt_mref",
                entry("object", specification_field("object")),
                entry("name", specification_field("name")),
                entry("sig", builder.field(builder.use("__sig"), "v", "value")),
            ),
        ),
    )
    _implementation_definition(builder, statements, shorthands, define, specification_field)
    define(
        "implementation_new",
        ("record", [("ty", "type")]),
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), specification_field("ty"), "vimpl_m")),
            return_method(
                builder,
                target_builder.error_code_value(
                    builder, loc(builder), "java implementation_new: ty must be a java.impl type"
                ),
            ),
        ),
        return_wrapper(builder, construct(builder, "vt_inew", entry("ty", specification_field("ty")))),
    )
    define(
        "host_new",
        ("record", [("cls", "type"), ("parameters", ("tuple", "type", eval_type(builder)))]),
        builder.if_only(
            builder.not_(
                target_builder.and_bool(
                    builder,
                    has_aspect(builder, xx(builder), specification_field("cls"), "vobj_m"),
                    aspect_call(builder, xx(builder), specification_field("cls"), "vobj_m", "host"),
                )
            ),
            return_method(
                builder,
                target_builder.error_code_value(
                    builder, loc(builder), "java host_new: cls must be a java.host_class type"
                ),
            ),
        ),
        builder.foreach(specification_field("parameters"), "__pt", builder.sequence(*type_members())),
        return_wrapper(
            builder,
            construct(
                builder,
                "vt_hnew",
                entry("cls", specification_field("cls")),
                entry("parameters", specification_field("parameters")),
            ),
        ),
    )
    for kind, is_field, on_interface in [
        ("static_fn", False, False),
        ("static_iface_fn", False, True),
        ("static_field", True, False),
    ]:
        define(
            kind,
            ("record", [("owner", "string"), ("name", "string"), ("ty", "type")]),
            builder.if_only(
                builder.not_(
                    has_aspect(builder, xx(builder), specification_field("ty"), "vtype_m" if is_field else "vfn_m")
                ),
                return_method(
                    builder,
                    target_builder.error_code_value(
                        builder,
                        loc(builder),
                        "java " + kind + ": ty must be a java" + (" type" if is_field else ".fn type"),
                    ),
                ),
            ),
            return_wrapper(
                builder,
                construct(
                    builder,
                    "vstatic",
                    entry("owner", specification_field("owner")),
                    entry("name", specification_field("name")),
                    entry("ty", specification_field("ty")),
                    entry(
                        "is_field",
                        builder.module_builder.as_(builder.boolean(is_field), target_builder.bool_type(builder)),
                    ),
                    entry(
                        "is_iface",
                        builder.module_builder.as_(builder.boolean(on_interface), target_builder.bool_type(builder)),
                    ),
                    entry("unit", builder.option_none(lowered_object_type(builder, "vunit"))),
                ),
            ),
        )
    # arrays, nulls, instanceof and checkcast
    element_checks = [
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), specification_field("element"), "vtype_m")),
            return_method(
                builder, target_builder.error_code_value(builder, loc(builder), "java array: elem must be a java type")
            ),
        ),
        builder.if_only(
            has_aspect(builder, xx(builder), specification_field("element"), "vvoid_m"),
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
                "vt_array",
                entry("element", specification_field("element")),
                entry("desc", descriptor_of(builder, xx(builder), specification_field("element"))),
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
                "vt_array_new",
                entry("element", specification_field("element")),
                entry("desc", descriptor_of(builder, xx(builder), specification_field("element"))),
            ),
        ),
    )

    def ref_ok(kind):
        return [
            builder.if_only(
                builder.not_(
                    target_builder.and_bool(
                        builder,
                        has_aspect(builder, xx(builder), specification_field("ty"), "vtype_m"),
                        builder.equal(
                            sort_of(builder, xx(builder), specification_field("ty")), builder.int_of(SORT_REFERENCE)
                        ),
                    )
                ),
                return_method(
                    builder,
                    target_builder.error_code_value(
                        builder, loc(builder), "java " + kind + ": ty must be a java reference type"
                    ),
                ),
            )
        ]

    define(
        "null_of",
        ("record", [("ty", "type")]),
        *ref_ok("null_of"),
        return_method(
            builder,
            ok_code_value(
                builder,
                java_code_value(
                    builder,
                    target_builder.code_none(builder, loc(builder)),
                    specification_field("ty"),
                    shorthands.operand("cnull"),
                ),
            ),
        ),
    )
    for kind, object_name in [("is", "vt_is"), ("cast", "vt_cast")]:
        define(
            kind,
            ("record", [("ty", "type")]),
            *ref_ok(kind),
            return_wrapper(builder, construct(builder, object_name, entry("ty", specification_field("ty")))),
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
    """Statements appending to `out` the end of a function body whose result is `r` (the body's code value) and
    whose declared result type is `ret`: a void function's `return` (a body yielding a value is the error), a valued
    function's result converted to `ret`, loaded and returned (a body yielding none, or one that ended, is the error);
    `fail_msg(msg)` / `fail_errs(errs)` leave with the error."""
    return [
        builder.let(
            "returns",
            target_builder.and_bool(
                builder,
                builder.not_(code_value_ended(builder, body_value)),
                builder.not_(has_aspect(builder, module_context, return_type, "vvoid_m")),
            ),
        ),
        builder.if_only(
            builder.not_(builder.use("returns")), append_code(builder, out, code_value_code(builder, body_value))
        ),
        builder.if_only(
            target_builder.and_bool(
                builder,
                builder.not_(code_value_ended(builder, body_value)),
                has_aspect(builder, module_context, return_type, "vvoid_m"),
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
                "__r",
                builder.sequence(
                    append_code(builder, out, code_value_code(builder, builder.use("__r"))),
                    builder.foreach(
                        host_call_record(
                            builder,
                            "host_load",
                            entry("xx", module_context),
                            entry(
                                "v",
                                reinterpret(
                                    builder, target_builder.code_value_value(builder, builder.use("__r")), "vval"
                                ),
                            ),
                        ),
                        "__li",
                        target_builder.push(builder, out, builder.use("__li")),
                    ),
                    target_builder.push(
                        builder,
                        out,
                        shorthands.symbolic_instruction(
                            "op",
                            opcode=host_call_record(
                                builder, "host_return_opcode", entry("xx", module_context), entry("ty", return_type)
                            ),
                        ),
                    ),
                ),
                fail_errors(builder.use("__r")),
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
    signature_method = builder.use("__sm")
    signature = builder.field(signature_method, "ty")
    define(
        "impl",
        ("record", [("name", "string"), ("object", "type"), ("inner", "type"), ("methods", methods_specification)]),
        builder.if_only(
            builder.not_(
                target_builder.and_bool(
                    builder,
                    has_aspect(builder, xx(builder), specification_field("object"), "vobj_m"),
                    builder.not_(aspect_call(builder, xx(builder), specification_field("object"), "vobj_m", "host")),
                )
            ),
            return_method(
                builder,
                target_builder.error_code_value(builder, loc(builder), "java impl: object must be a java.object type"),
            ),
        ),
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), specification_field("inner"), "vtype_m")),
            return_method(
                builder, target_builder.error_code_value(builder, loc(builder), "java impl: inner must be a java type")
            ),
        ),
        builder.let("__oo", reinterpret(builder, specification_field("object"), "vt_obj")),
        builder.let("__om", builder.call_method(builder.use("__oo"), "methods", builder.tuple())),
        builder.let("__id", target_builder.fresh_unique(builder)),
        builder.let("__sym", target_builder.symbol_of(builder, specification_field("name"), builder.use("__id"), "$")),
        builder.let("__idesc", descriptor_of(builder, xx(builder), specification_field("inner"))),
        builder.let("__nf", builder.list_new(lowered_object_type(builder, "vunit"))),
        builder.let("__nt", builder.list_new(lowered_object_type(builder, "vunit"))),
        builder.let("__nu", builder.list_new(lowered_object_type(builder, "vdepuse"))),
        builder.let("__vms", builder.list_new(builder.lower(builder.use("vmethod_r_t")))),
        target_builder.push(
            builder,
            builder.use("__vms"),
            java_method_record(
                builder,
                builder.string("<init>"),
                builder.concatenate(builder.string("("), builder.use("__idesc"), builder.string(")V")),
                builder.int_of(PUBLIC),
                constructor_instructions(
                    builder,
                    shorthands,
                    xx(builder),
                    builder.use("__sym"),
                    builder.string(OBJECT),
                    builder.list_new(string_type(builder), builder.string("inner")),
                    builder.list_new(eval_type(builder), specification_field("inner")),
                ),
            ),
        ),
        builder.let(
            "__ims",
            builder.list_new(
                builder.record(
                    entry("key", builder.module_builder.types_constkey()),
                    entry("name", string_type(builder)),
                    entry("ty", eval_type(builder)),
                )
            ),
        ),
        builder.foreach(
            builder.use("__om"),
            "__sm",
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
                                builder.string("java impl misses the method "), builder.field(signature_method, "name")
                            ),
                        ),
                    ),
                ),
                builder.let(
                    "__me",
                    builder.call_method(specification_field("methods"), "get", builder.field(signature_method, "name")),
                ),
                builder.let("__mparams", aspect_call(builder, xx(builder), signature, "vfn_m", "parameters")),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            builder.field(builder.field(builder.use("__me"), "parameters"), "len"),
                            builder.field(builder.use("__mparams"), "len"),
                        )
                    ),
                    return_method(
                        builder,
                        target_builder.error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("java impl method "),
                                builder.field(signature_method, "name"),
                                builder.string(" names a parameter per argument"),
                            ),
                        ),
                    ),
                ),
                builder.let("__ps", builder.list_new(builder.lower(builder.use("vparam_r_t")))),
                builder.let("__islot", builder.record(entry("v", builder.int_of(1)))),
                target_builder.zip_lists(
                    builder,
                    builder.field(builder.use("__me"), "parameters"),
                    builder.use("__mparams"),
                    "__pn",
                    "__pt",
                    eval_type(builder),
                    builder.sequence(
                        target_builder.push(
                            builder,
                            builder.use("__ps"),
                            builder.module_builder.as_(
                                builder.record(entry("name", builder.use("__pn")), entry("ty", builder.use("__pt"))),
                                builder.lower(builder.use("vparam_r_t")),
                            ),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("__islot"), "v"),
                            builder.module_builder.operator_add(
                                builder.field(builder.use("__islot"), "v"),
                                width_of(builder, xx(builder), builder.use("__pt")),
                            ),
                        ),
                    ),
                ),
                target_builder.push(
                    builder,
                    builder.use("__ps"),
                    builder.module_builder.as_(
                        builder.record(
                            entry("name", builder.string("inner")), entry("ty", specification_field("inner"))
                        ),
                        builder.lower(builder.use("vparam_r_t")),
                    ),
                ),
                builder.let(
                    "__floc", builder.call(builder.eval_builtin("expr_loc"), builder.field(builder.use("__me"), "body"))
                ),
                *module_new_statements(builder, target_builder.fresh_unique(builder)),
                builder.let(
                    "__r",
                    target_builder.unwrap_code_value_method(
                        builder,
                        builder.call_method(
                            builder.use("m"),
                            "lower",
                            builder.record(
                                entry("parameters", builder.use("__ps")),
                                entry("exc", aspect_call(builder, xx(builder), signature, "vfn_m", "throws")),
                                entry("base", builder.int_of(1)),
                                entry("body", builder.field(builder.use("__me"), "body")),
                            ),
                        ),
                    ),
                ),
                builder.let("__ins", instructions_new(builder)),
                target_builder.push(builder, builder.use("__ins"), shorthands.local("aload", builder.int_of(0))),
                target_builder.push(
                    builder,
                    builder.use("__ins"),
                    shorthands.field("getfield", builder.use("__sym"), builder.string("inner"), builder.use("__idesc")),
                ),
                store_into(
                    builder,
                    builder.use("__ins"),
                    builder.field(builder.use("__islot"), "v"),
                    specification_field("inner"),
                ),
                *_function_return(
                    builder,
                    shorthands,
                    xx(builder),
                    builder.field(signature_method, "name"),
                    builder.use("__floc"),
                    aspect_call(builder, xx(builder), signature, "vfn_m", "ret"),
                    builder.use("__r"),
                    builder.use("__ins"),
                    lambda message: return_method(
                        builder, target_builder.error_code_value(builder, builder.use("__floc"), message)
                    ),
                    lambda errors: return_method(builder, builder.eresult_errors(code_value_type(builder), errors)),
                ),
                builder.let("__n", builder.call_method(builder.use("m"), "needs", builder.tuple())),
                builder.foreach(
                    builder.call_method(builder.use("__n"), "funcs", builder.tuple()),
                    "__u",
                    target_builder.push(builder, builder.use("__nf"), builder.use("__u")),
                ),
                builder.foreach(
                    builder.call_method(builder.use("__n"), "tunits", builder.tuple()),
                    "__u",
                    target_builder.push(builder, builder.use("__nt"), builder.use("__u")),
                ),
                builder.foreach(
                    builder.call_method(builder.use("__n"), "uses", builder.tuple()),
                    "__u",
                    target_builder.push(builder, builder.use("__nu"), builder.use("__u")),
                ),
                target_builder.push(
                    builder,
                    builder.use("__vms"),
                    java_method_record(
                        builder,
                        builder.field(signature_method, "name"),
                        method_descriptor_of(builder, xx(builder), signature),
                        builder.int_of(PUBLIC),
                        builder.call_method(builder.use("m"), "resolve_guards", builder.use("__ins")),
                        exception_classes(
                            builder, xx(builder), aspect_call(builder, xx(builder), signature, "vfn_m", "throws")
                        ),
                    ),
                ),
                target_builder.push(
                    builder,
                    builder.use("__ims"),
                    builder.record(
                        entry("key", builder.field(signature_method, "key")),
                        entry("name", builder.field(signature_method, "name")),
                        entry("ty", signature),
                    ),
                ),
            ),
        ),
        builder.let(
            "__unit",
            unit_of(
                builder,
                shorthands,
                builder.use("__sym"),
                "cls",
                java_class_record(
                    builder,
                    builder.use("__sym"),
                    builder.string(OBJECT),
                    builder.list_new(
                        string_type(builder), builder.call_method(builder.use("__oo"), "name", builder.tuple())
                    ),
                    builder.int_of(PUBLIC | ACCESS["final"] | ACCESS["super"]),
                    builder.list_new(
                        builder.lower(builder.use("vfield_r_t")),
                        builder.module_builder.as_(
                            builder.record(
                                entry("name", builder.string("inner")),
                                entry("desc", builder.use("__idesc")),
                                entry("flags", builder.int_of(PUBLIC | ACCESS["final"])),
                            ),
                            builder.lower(builder.use("vfield_r_t")),
                        ),
                    ),
                    builder.use("__vms"),
                ),
                construct(
                    builder,
                    "vneeds",
                    entry("id", target_builder.fresh_unique(builder)),
                    entry("funcs", builder.use("__nf")),
                    entry("tunits", builder.use("__nt")),
                    entry("uses", builder.use("__nu")),
                ),
                loc(builder),
            ),
        ),
        return_type_object(
            builder,
            construct(
                builder,
                "vt_impl",
                entry("id", builder.use("__id")),
                entry("sym", builder.use("__sym")),
                entry("name", specification_field("name")),
                entry("object", specification_field("object")),
                entry("inner", specification_field("inner")),
                entry("methods", builder.use("__ims")),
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
        "vmod",
        "xx",
        builder.call(builder.module_builder.types_option(), builder.types_expr_context()),
    )
    statements.append(
        builder.method_implementation(
            builder.use("vmod"),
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
        "vmod",
        "fresh_local",
        shorthands.int,
        shorthands.int,
        builder.sequence(
            builder.let("n", inner_field(builder, "locals")),
            builder.module_builder.set(
                inner_field(builder, "locals"),
                builder.module_builder.operator_add(builder.use("n"), builder.use("arg")),
            ),
            builder.return_(builder.use("n")),
        ),
    )
    method(
        builder,
        statements,
        "vmod",
        "label_fresh",
        builder.tuple(),
        shorthands.int,
        builder.sequence(
            builder.let("n", inner_field(builder, "n")),
            builder.increment(inner_field(builder, "n")),
            builder.return_(builder.use("n")),
        ),
    )
    method(
        builder,
        statements,
        "vmod",
        "label_of",
        builder.types_jump_key(),
        shorthands.int,
        body(
            builder,
            builder.foreach(
                inner_field(builder, "labels"),
                "l",
                builder.if_only(
                    builder.equal(builder.field(builder.use("l"), "key"), builder.use("arg")),
                    return_method(builder, builder.field(builder.use("l"), "label")),
                ),
            ),
            builder.let("n", inner_field(builder, "n")),
            builder.increment(inner_field(builder, "n")),
            target_builder.push(
                builder,
                inner_field(builder, "labels"),
                builder.module_builder.as_(
                    builder.record(entry("key", builder.use("arg")), entry("label", builder.use("n"))),
                    builder.lower(builder.use("vlabel_r_t")),
                ),
            ),
            builder.return_(builder.use("n")),
        ),
    )
    # the local carrying a block's value into its landing (allocated at the first exit or landing naming it)
    method(
        builder,
        statements,
        "vmod",
        "exit_local",
        builder.tuple(builder.types_jump_key(), shorthands.int),
        shorthands.int,
        body(
            builder,
            builder.foreach(
                inner_field(builder, "exits"),
                "s",
                builder.if_only(
                    builder.equal(builder.field(builder.use("s"), "key"), library.argument_element(0)),
                    return_method(builder, builder.field(builder.use("s"), "index")),
                ),
            ),
            builder.let("n", inner_field(builder, "locals")),
            builder.module_builder.set(
                inner_field(builder, "locals"),
                builder.module_builder.operator_add(builder.use("n"), library.argument_element(1)),
            ),
            target_builder.push(
                builder,
                inner_field(builder, "exits"),
                builder.module_builder.as_(
                    builder.record(entry("key", library.argument_element(0)), entry("index", builder.use("n"))),
                    builder.lower(builder.use("vslot_r_t")),
                ),
            ),
            builder.return_(builder.use("n")),
        ),
    )
    # the local holding a landing's exception
    method(
        builder,
        statements,
        "vmod",
        "exc_local",
        builder.types_jump_key(),
        shorthands.int,
        body(
            builder,
            builder.foreach(
                inner_field(builder, "excs"),
                "s",
                builder.if_only(
                    builder.equal(builder.field(builder.use("s"), "key"), builder.use("arg")),
                    return_method(builder, builder.field(builder.use("s"), "index")),
                ),
            ),
            builder.let("n", inner_field(builder, "locals")),
            builder.increment(inner_field(builder, "locals")),
            target_builder.push(
                builder,
                inner_field(builder, "excs"),
                builder.module_builder.as_(
                    builder.record(entry("key", builder.use("arg")), entry("index", builder.use("n"))),
                    builder.lower(builder.use("vslot_r_t")),
                ),
            ),
            builder.return_(builder.use("n")),
        ),
    )
    # a declared type's class among this builder's units, once
    method(
        builder,
        statements,
        "vmod",
        "use_unit",
        object_type(builder, "vunit"),
        builder.tuple(),
        body(
            builder,
            builder.foreach(
                inner_field(builder, "tunits"),
                "u",
                builder.if_only(
                    builder.equal(
                        builder.call_method(builder.use("u"), "sym", builder.tuple()),
                        builder.call_method(builder.use("arg"), "sym", builder.tuple()),
                    ),
                    return_method(builder, builder.tuple()),
                ),
            ),
            target_builder.push(builder, inner_field(builder, "tunits"), builder.use("arg")),
            builder.return_(builder.tuple()),
        ),
    )
    # the exception destinations transferred to (a guard, a throw, a landing's way on): a catch landing is emitted
    # only when some transfer reaches it
    method(
        builder,
        statements,
        "vmod",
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
        "vmod",
        "dest_is_used",
        builder.types_jump_key(),
        shorthands.bool,
        body(
            builder,
            builder.foreach(
                inner_field(builder, "dests"),
                "d",
                builder.if_only(
                    builder.equal(builder.use("d"), builder.use("arg")), return_method(builder, library.true())
                ),
            ),
            builder.return_(library.false()),
        ),
    )
    # the landings' classes: `land_cls` a landing catching a class, `land_parent` a landing passing the exception on
    # to its parent landing (none: out of the function, whose exception class it is)
    method(
        builder,
        statements,
        "vmod",
        "land_cls",
        builder.record(entry("key", builder.types_jump_key()), entry("cls", shorthands.str)),
        builder.tuple(),
        builder.sequence(
            target_builder.push(
                builder,
                inner_field(builder, "land_cls"),
                builder.module_builder.as_(
                    builder.record(entry("key", argument(builder, "key")), entry("cls", argument(builder, "cls"))),
                    builder.lower(builder.use("vland_cls_r_t")),
                ),
            ),
            builder.return_(builder.tuple()),
        ),
    )
    method(
        builder,
        statements,
        "vmod",
        "land_parent",
        builder.record(
            entry("key", builder.types_jump_key()),
            entry("parent", builder.call(builder.module_builder.types_option(), builder.types_jump_key())),
        ),
        builder.tuple(),
        builder.sequence(
            target_builder.push(
                builder,
                inner_field(builder, "land_parent"),
                builder.module_builder.as_(
                    builder.record(
                        entry("key", argument(builder, "key")), entry("parent", argument(builder, "parent"))
                    ),
                    builder.lower(builder.use("vland_parent_r_t")),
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
        "vmod",
        "catch_of",
        builder.types_jump_key(),
        shorthands.str,
        body(
            builder,
            builder.let("cur", builder.record(entry("v", builder.use("arg")))),
            library.for_range(
                "__co",
                "__ci",
                builder.module_builder.operator_add(
                    builder.field(inner_field(builder, "land_parent"), "len"), builder.int_of(1)
                ),
                builder.foreach(
                    inner_field(builder, "land_cls"),
                    "lc",
                    builder.if_only(
                        builder.equal(builder.field(builder.use("lc"), "key"), builder.field(builder.use("cur"), "v")),
                        return_method(builder, builder.field(builder.use("lc"), "cls")),
                    ),
                ),
                builder.let(
                    "nx",
                    builder.record(
                        entry("v", builder.option_none(builder.types_jump_key())), entry("hit", library.false())
                    ),
                ),
                builder.foreach(
                    inner_field(builder, "land_parent"),
                    "lp",
                    builder.if_only(
                        builder.equal(builder.field(builder.use("lp"), "key"), builder.field(builder.use("cur"), "v")),
                        builder.sequence(
                            builder.module_builder.set(builder.field(builder.use("nx"), "hit"), library.true()),
                            builder.module_builder.set(
                                builder.field(builder.use("nx"), "v"), builder.field(builder.use("lp"), "parent")
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.not_(builder.field(builder.use("nx"), "hit")),
                    builder.module_builder.panic(
                        builder.string("java: an exception destination has no landing recorded")
                    ),
                ),
                builder.match_of(
                    builder.field(builder.use("nx"), "v"),
                    "__np",
                    None,
                    entry(
                        "some", builder.module_builder.set(builder.field(builder.use("cur"), "v"), builder.use("__np"))
                    ),
                    entry(
                        "none",
                        builder.match_of(
                            inner_field(builder, "exc_cls"),
                            "__ec",
                            None,
                            entry("some", return_method(builder, builder.use("__ec"))),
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
        "vmod",
        "resolve_guards",
        builder.list_type(builder.use("vinsn_t")),
        builder.list_type(builder.use("vinsn_t")),
        body(
            builder,
            builder.let("out", instructions_new(builder)),
            builder.foreach(
                builder.use("arg"),
                "__in",
                shorthands.match(
                    builder.use("__in"),
                    "__g",
                    [
                        (
                            "guard",
                            target_builder.push(
                                builder,
                                builder.use("out"),
                                shorthands.symbolic_instruction(
                                    "try_catch",
                                    start=builder.field(builder.use("__g"), "start"),
                                    end=builder.field(builder.use("__g"), "end"),
                                    handler=builder.field(builder.use("__g"), "handler"),
                                    catch=builder.option_some(
                                        shorthands.str,
                                        builder.call_method(
                                            outer(builder), "catch_of", builder.field(builder.use("__g"), "dest")
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ],
                    target_builder.push(builder, builder.use("out"), builder.use("__in")),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    target_builder.use_cell_method(builder, statements, "vmod", "vcell", "vdepuse")
    target_builder.builder_child(builder, statements, "vmod", lambda id_: module_new_statements(builder, id_))
    method(
        builder,
        statements,
        "vmod",
        "needs",
        builder.tuple(),
        object_type(builder, "vneeds"),
        construct(
            builder,
            "vneeds",
            entry("id", inner_field(builder, "id")),
            entry("funcs", inner_field(builder, "funcs")),
            entry("tunits", inner_field(builder, "tunits")),
            entry("uses", inner_field(builder, "uses")),
        ),
    )
    parameters_type = builder.list_type(builder.use("vparam_r_t"))
    # `context({params, exc, base})`: the expression context a body compiles in: the parameters bound to the first
    # locals (from `base`: 0 for a static method), the builder as the target, the function's exception type
    method(
        builder,
        statements,
        "vmod",
        "context",
        builder.record(
            entry("parameters", parameters_type),
            entry("exc", builder.call(builder.module_builder.types_option(), eval_type(builder))),
            entry("base", shorthands.int),
            entry("loc", loc_type(builder)),
        ),
        builder.call(builder.module_builder.types_eresult(), builder.types_expr_context()),
        body(
            builder,
            builder.let("vx", builder.call(builder.eval_builtin("eval_context"), builder.tuple())),
            builder.let(
                "tgt",
                builder.module_builder.as_(
                    construct(builder, "vtarget", entry("module", outer(builder))), builder.module_builder.eval_target()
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
                        entry("target", builder.use("tgt")),
                        entry("vx", builder.use("vx")),
                        entry("exception_type", argument(builder, "exc")),
                    ),
                ),
            ),
            builder.module_builder.set(
                inner_field(builder, "exc_cls"),
                builder.match_of(
                    argument(builder, "exc"),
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
            builder.let("slot", builder.record(entry("v", argument(builder, "base")))),
            target_builder.gather_let(builder, "__pac"),
            builder.foreach(
                argument(builder, "parameters"),
                "pn",
                builder.module_builder.labeled(
                    "__pab",
                    builder.sequence(
                        builder.let(
                            "pib",
                            aspect_lookup(
                                builder,
                                builder.use("parameter_context"),
                                builder.field(builder.use("pn"), "ty"),
                                builder.module_builder.eval_aspect_initial_bind(),
                            ),
                        ),
                        builder.if_only(
                            builder.not_(builder.field(builder.use("pib"), "is_some")),
                            target_builder.fail_collect(builder, "__pac", builder.module_builder.return_label("__pab"))(
                                builder.concatenate(
                                    builder.string("java: "),
                                    type_description(builder, builder.field(builder.use("pn"), "ty")),
                                    builder.string(" cannot be a parameter"),
                                )
                            ),
                        ),
                        builder.let("pindex", builder.field(builder.use("slot"), "v")),
                        builder.module_builder.set(
                            builder.field(builder.use("slot"), "v"),
                            builder.module_builder.operator_add(
                                builder.field(builder.use("slot"), "v"),
                                width_of(
                                    builder, builder.use("parameter_context"), builder.field(builder.use("pn"), "ty")
                                ),
                            ),
                        ),
                        builder.call_method(
                            builder.use("entries"),
                            "put",
                            builder.tuple(
                                builder.field(builder.use("pn"), "name"),
                                target_builder.unwrap_or(
                                    builder,
                                    target_builder.interface_call(
                                        builder,
                                        builder.module_builder.eval_aspect_initial_bind(),
                                        "initial_bind",
                                        builder.field(builder.use("pib"), "value"),
                                        builder.record(
                                            entry("xx", builder.use("parameter_context")),
                                            entry("loc", argument(builder, "loc")),
                                            entry(
                                                "slot",
                                                construct(
                                                    builder,
                                                    "vbinding",
                                                    entry("index", builder.use("pindex")),
                                                    entry("ty", builder.field(builder.use("pn"), "ty")),
                                                ),
                                            ),
                                        ),
                                    ),
                                    target_builder.fail_collect(
                                        builder, "__pac", builder.module_builder.return_label("__pab")
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            target_builder.fail_gathered(
                builder,
                "__pac",
                target_builder.fail_eresult(builder, builder.types_expr_context(), argument(builder, "loc")),
            ),
            builder.module_builder.set(inner_field(builder, "locals"), builder.field(builder.use("slot"), "v")),
            builder.let(
                "sc",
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
                            entry("scope", builder.use("sc")),
                            entry("target", builder.use("tgt")),
                            entry("vx", builder.use("vx")),
                            entry("exception_type", argument(builder, "exc")),
                        ),
                    ),
                )
            ),
        ),
    )
    method(
        builder,
        statements,
        "vmod",
        "lower",
        builder.record(
            entry("parameters", parameters_type),
            entry("exc", builder.call(builder.module_builder.types_option(), eval_type(builder))),
            entry("base", shorthands.int),
            entry("body", builder.module_builder.types_expr()),
        ),
        eresult_code_value_type(builder),
        body(
            builder,
            builder.let(
                "ctx",
                target_builder.unwrap_method(
                    builder,
                    builder.call_method(
                        outer(builder),
                        "context",
                        builder.record(
                            entry("parameters", argument(builder, "parameters")),
                            entry("exc", argument(builder, "exc")),
                            entry("base", argument(builder, "base")),
                            entry("loc", builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body"))),
                        ),
                    ),
                    code_value_type(builder),
                ),
            ),
            builder.let(
                "r",
                target_builder.unwrap_code_value_method(
                    builder,
                    builder.call(
                        builder.module_builder.eval_const_eval_function(),
                        builder.record(entry("xx", builder.use("ctx")), entry("staged", argument(builder, "body"))),
                    ),
                ),
            ),
            target_builder.function_result_check(
                builder,
                builder.use("ctx"),
                builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body")),
                builder.use("r"),
                lambda errors: return_method(builder, builder.eresult_errors(code_value_type(builder), errors)),
            ),
            builder.return_(ok_code_value(builder, builder.use("r"))),
        ),
    )
    method(
        builder,
        statements,
        "vmod",
        "typed_params",
        builder.record(entry("parameters", builder.list_type(string_type(builder))), entry("ty", eval_type(builder))),
        parameters_type,
        builder.sequence(
            builder.let("mxx", inner_field(builder, "xx", "value")),
            builder.let(
                "parameter_types",
                aspect_call(builder, builder.use("mxx"), argument(builder, "ty"), "vfn_m", "parameters"),
            ),
            builder.let("ps", builder.list_new(builder.lower(builder.use("vparam_r_t")))),
            builder.let("pi", builder.record(entry("v", builder.int_of(0)))),
            builder.foreach(
                argument(builder, "parameters"),
                "pn",
                builder.sequence(
                    target_builder.push(
                        builder,
                        builder.use("ps"),
                        builder.module_builder.as_(
                            builder.record(
                                entry("name", builder.use("pn")),
                                entry(
                                    "ty",
                                    builder.call_method(
                                        builder.use("parameter_types"), "get", builder.field(builder.use("pi"), "v")
                                    ),
                                ),
                            ),
                            builder.lower(builder.use("vparam_r_t")),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("pi"), "v")),
                ),
            ),
            builder.return_(builder.use("ps")),
        ),
    )
    # `func_at({sym, name, params, ty, body})`: the function compiled from its staged body into the class `sym`
    # (a static `call`), a unit of this builder
    method(
        builder,
        statements,
        "vmod",
        "func_at",
        builder.record(
            entry("sym", string_type(builder)),
            entry("name", string_type(builder)),
            entry("parameters", builder.list_type(string_type(builder))),
            entry("type", eval_type(builder)),
            entry("body", builder.module_builder.types_expr()),
        ),
        eresult_string_type(builder),
        body(
            builder,
            builder.let("floc", builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body"))),
            builder.let("mxx", inner_field(builder, "xx", "value")),
            builder.let(
                "ps",
                builder.call_method(
                    outer(builder),
                    "typed_params",
                    builder.record(
                        entry("parameters", argument(builder, "parameters")), entry("ty", argument(builder, "type"))
                    ),
                ),
            ),
            builder.let(
                "r",
                target_builder.unwrap_method(
                    builder,
                    builder.call_method(
                        outer(builder),
                        "lower",
                        builder.record(
                            entry("parameters", builder.use("ps")),
                            entry(
                                "exc",
                                aspect_call(builder, builder.use("mxx"), argument(builder, "type"), "vfn_m", "throws"),
                            ),
                            entry("base", builder.int_of(0)),
                            entry("body", argument(builder, "body")),
                        ),
                    ),
                    string_type(builder),
                ),
            ),
            builder.let("ret", aspect_call(builder, builder.use("mxx"), argument(builder, "type"), "vfn_m", "ret")),
            builder.let("out", instructions_new(builder)),
            *_function_return(
                builder,
                shorthands,
                builder.use("mxx"),
                argument(builder, "name"),
                builder.use("floc"),
                builder.use("ret"),
                builder.use("r"),
                builder.use("out"),
                lambda message: return_method(
                    builder, builder.eresult_error(string_type(builder), builder.use("floc"), message)
                ),
                lambda errors: return_method(builder, builder.eresult_errors(string_type(builder), errors)),
            ),
            target_builder.push(
                builder,
                inner_field(builder, "funcs"),
                unit_of(
                    builder,
                    shorthands,
                    argument(builder, "sym"),
                    "fn",
                    java_method_record(
                        builder,
                        argument(builder, "sym"),
                        method_descriptor_of(builder, builder.use("mxx"), argument(builder, "type")),
                        builder.int_of(PUBLIC | STATIC),
                        builder.call_method(outer(builder), "resolve_guards", builder.use("out")),
                        exception_classes(
                            builder,
                            builder.use("mxx"),
                            aspect_call(builder, builder.use("mxx"), argument(builder, "type"), "vfn_m", "throws"),
                        ),
                    ),
                    builder.call_method(outer(builder), "needs", builder.tuple()),
                    builder.use("floc"),
                ),
            ),
            builder.return_(builder.eresult_ok(string_type(builder), argument(builder, "sym"))),
        ),
    )
    # `run(body)`: the application's `main`: the body compiled (its `args` in local 0) into the class `Main`
    statements.append(
        builder.method_implementation(
            builder.use("vmod"),
            "run",
            builder.module_builder.types_expr(),
            builder.option_type_some(eresult_code_value_type(builder)),
            builder.module_builder.option_none_type(),
            builder.stage(
                body(
                    builder,
                    builder.let(
                        "r",
                        target_builder.unwrap_code_value_method(
                            builder,
                            builder.call_method(
                                outer(builder),
                                "lower",
                                builder.record(
                                    entry(
                                        "parameters",
                                        builder.list_new(
                                            builder.lower(builder.use("vparam_r_t")),
                                            builder.module_builder.as_(
                                                builder.record(
                                                    entry("name", builder.string("args")),
                                                    entry(
                                                        "ty",
                                                        java_array_type(
                                                            builder,
                                                            java_string_type(builder),
                                                            builder.string("Ljava/lang/String;"),
                                                        ),
                                                    ),
                                                ),
                                                builder.lower(builder.use("vparam_r_t")),
                                            ),
                                        ),
                                    ),
                                    entry("exc", builder.option_none(eval_type(builder))),
                                    entry("base", builder.int_of(0)),
                                    entry("body", builder.use("arg")),
                                ),
                            ),
                        ),
                    ),
                    builder.let("out", instructions_new(builder)),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("r"))),
                    builder.if_only(
                        builder.not_(code_value_ended(builder, builder.use("r"))),
                        target_builder.push(builder, builder.use("out"), shorthands.opcode("return")),
                    ),
                    target_builder.push(
                        builder,
                        inner_field(builder, "funcs"),
                        unit_of(
                            builder,
                            shorthands,
                            builder.string("Main"),
                            "cls",
                            java_class_record(
                                builder,
                                builder.string("Main"),
                                builder.string(OBJECT),
                                builder.list_new(string_type(builder)),
                                builder.int_of(PUBLIC | ACCESS["super"]),
                                builder.list_new(builder.lower(builder.use("vfield_r_t"))),
                                builder.list_new(
                                    builder.lower(builder.use("vmethod_r_t")),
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
                    builder.return_(ok_code_value(builder, builder.use("r"))),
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
        """The statement assembling `spec` into a jar entry named `sym` (its errors gathered in `__apc`)."""
        return builder.match_eresult(
            host_call_record(
                builder,
                "host_class_bytes",
                entry("spec", specification),
                entry("holders", builder.use("holders")),
                entry("supers", builder.use("supers")),
                entry("loc", loc_),
            ),
            "__b",
            target_builder.push(
                builder,
                builder.use("entries"),
                builder.call(
                    builder.lower(builder.field(builder.use("jar"), "class_entry")),
                    builder.tuple(symbol, builder.use("__b")),
                ),
            ),
            builder.foreach(builder.use("__b"), "__error", builder.push(builder.use("__apc"), builder.use("__error"))),
        )

    method(
        builder,
        statements,
        "vmod",
        "app",
        builder.tuple(),
        builder.call(builder.module_builder.types_eresult(), app_type),
        body(
            builder,
            *target_builder.render_gather(builder, "vneeds", "vunit", app_type),
            builder.let("fsyms", builder.list_new(shorthands.str)),
            builder.let("fmethods", builder.list_new(builder.lower(builder.use("vmethod_r_t")))),
            builder.let("flocs", builder.list_new(loc_type(builder))),
            builder.let("cunits", builder.list_new(lowered_object_type(builder, "vunit"))),
            builder.let("jrecs", builder.list_new(jar_record_type(builder))),
            builder.foreach(
                builder.use("units"),
                "u",
                shorthands.match(
                    builder.call_method(builder.use("u"), "spec", builder.tuple()),
                    "__sp",
                    [
                        (
                            "fn",
                            builder.sequence(
                                target_builder.push(
                                    builder,
                                    builder.use("fsyms"),
                                    builder.call_method(builder.use("u"), "sym", builder.tuple()),
                                ),
                                target_builder.push(
                                    builder, builder.use("fmethods"), builder.field(builder.use("__sp"), "method")
                                ),
                                target_builder.push(
                                    builder,
                                    builder.use("flocs"),
                                    builder.call_method(builder.use("u"), "loc", builder.tuple()),
                                ),
                            ),
                        ),
                        ("cls", target_builder.push(builder, builder.use("cunits"), builder.use("u"))),
                        (
                            "jar",
                            target_builder.push(
                                builder,
                                builder.use("jrecs"),
                                builder.record(
                                    entry(
                                        "jar",
                                        target_builder.value_object(
                                            builder, "vt_jar", builder.field(builder.use("__sp"), "jar")
                                        ),
                                    ),
                                    entry("loc", builder.call_method(builder.use("u"), "loc", builder.tuple())),
                                ),
                            ),
                        ),
                    ],
                    None,
                ),
            ),
            # pack: holder index per function method
            builder.let("holders", builder.map_new(shorthands.str, shorthands.str)),
            builder.let("hidx", builder.list_new(shorthands.int)),
            builder.let(
                "hs",
                builder.record(
                    entry("n", builder.int_of(0)), entry("sum", builder.int_of(0)), entry("count", builder.int_of(0))
                ),
            ),
            library.for_range(
                "__pk",
                "__fi",
                builder.field(builder.use("fmethods"), "len"),
                builder.let(
                    "__pb",
                    host_call(builder, "host_pool_bound", shorthands.get(builder.use("fmethods"), builder.use("__fi"))),
                ),
                builder.if_only(
                    target_builder.and_bool(
                        builder,
                        shorthands.gt(builder.field(builder.use("hs"), "count"), builder.int_of(0)),
                        shorthands.gt(
                            builder.module_builder.operator_add(
                                builder.field(builder.use("hs"), "sum"), builder.use("__pb")
                            ),
                            builder.int_of(POOL_PACK),
                        ),
                    ),
                    builder.sequence(
                        builder.increment(builder.field(builder.use("hs"), "n")),
                        builder.module_builder.set(builder.field(builder.use("hs"), "sum"), builder.int_of(0)),
                        builder.module_builder.set(builder.field(builder.use("hs"), "count"), builder.int_of(0)),
                    ),
                ),
                builder.call_method(
                    builder.use("holders"),
                    "put",
                    builder.tuple(
                        shorthands.get(builder.use("fsyms"), builder.use("__fi")),
                        holder_name(builder.field(builder.use("hs"), "n")),
                    ),
                ),
                target_builder.push(builder, builder.use("hidx"), builder.field(builder.use("hs"), "n")),
                builder.module_builder.set(
                    builder.field(builder.use("hs"), "sum"),
                    builder.module_builder.operator_add(builder.field(builder.use("hs"), "sum"), builder.use("__pb")),
                ),
                builder.increment(builder.field(builder.use("hs"), "count")),
            ),
            builder.let(
                "nholders",
                builder.if_else(
                    builder.equal(builder.field(builder.use("fmethods"), "len"), builder.int_of(0)),
                    builder.int_of(0),
                    builder.module_builder.operator_add(builder.field(builder.use("hs"), "n"), builder.int_of(1)),
                ),
            ),
            # the hierarchy: every class unit's superclass, every holder's (Object)
            builder.let("supers", builder.map_new(shorthands.str, shorthands.str)),
            builder.foreach(
                builder.use("cunits"),
                "u",
                shorthands.match(
                    builder.call_method(builder.use("u"), "spec", builder.tuple()),
                    "__sp",
                    [
                        (
                            "cls",
                            builder.call_method(
                                builder.use("supers"),
                                "put",
                                builder.tuple(
                                    builder.field(builder.use("__sp"), "cls", "name"),
                                    builder.field(builder.use("__sp"), "cls", "super_name"),
                                ),
                            ),
                        )
                    ],
                    builder.sequence(),
                ),
            ),
            builder.foreach(
                builder.use("jrecs"),
                "__jr",
                builder.foreach(
                    builder.call_method(builder.field(builder.use("__jr"), "jar"), "supers", builder.tuple()),
                    "__js",
                    builder.call_method(
                        builder.use("supers"),
                        "put",
                        builder.tuple(
                            builder.field(builder.use("__js"), "key"), builder.field(builder.use("__js"), "value")
                        ),
                    ),
                ),
            ),
            library.for_range(
                "__hs",
                "__hi",
                builder.use("nholders"),
                builder.call_method(
                    builder.use("supers"),
                    "put",
                    builder.tuple(holder_name(builder.use("__hi")), builder.string(OBJECT)),
                ),
            ),
            target_builder.gather_let(builder, "__apc"),
            builder.let("entries", builder.list_new(entry_type)),
            builder.foreach(
                builder.use("cunits"),
                "u",
                shorthands.match(
                    builder.call_method(builder.use("u"), "spec", builder.tuple()),
                    "__sp",
                    [
                        (
                            "cls",
                            class_entry(
                                builder.call_method(builder.use("u"), "sym", builder.tuple()),
                                builder.field(builder.use("__sp"), "cls"),
                                builder.call_method(builder.use("u"), "loc", builder.tuple()),
                            ),
                        )
                    ],
                    builder.sequence(),
                ),
            ),
            library.for_range(
                "__hb",
                "__hi",
                builder.use("nholders"),
                builder.let("__hm", builder.list_new(builder.lower(builder.use("vmethod_r_t")))),
                builder.let("__hl", builder.record(entry("v", builder.option_none(loc_type(builder))))),
                library.for_range(
                    "__hm_l",
                    "__fi",
                    builder.field(builder.use("fmethods"), "len"),
                    builder.if_only(
                        builder.equal(shorthands.get(builder.use("hidx"), builder.use("__fi")), builder.use("__hi")),
                        builder.sequence(
                            target_builder.push(
                                builder,
                                builder.use("__hm"),
                                shorthands.get(builder.use("fmethods"), builder.use("__fi")),
                            ),
                            builder.if_only(
                                builder.not_(builder.field(builder.use("__hl"), "v", "is_some")),
                                builder.module_builder.set(
                                    builder.field(builder.use("__hl"), "v"),
                                    builder.option_some(
                                        loc_type(builder), shorthands.get(builder.use("flocs"), builder.use("__fi"))
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                class_entry(
                    holder_name(builder.use("__hi")),
                    java_class_record(
                        builder,
                        holder_name(builder.use("__hi")),
                        builder.string(OBJECT),
                        builder.list_new(string_type(builder)),
                        builder.int_of(PUBLIC | ACCESS["super"]),
                        builder.list_new(builder.lower(builder.use("vfield_r_t"))),
                        builder.use("__hm"),
                    ),
                    builder.field(builder.use("__hl"), "v", "value"),
                ),
            ),
            *fat_jar_statements(builder, shorthands, builder.use("jrecs"), builder.use("entries"), "__apc"),
            target_builder.fail_gathered(
                builder,
                "__apc",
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
                                builder.lower(builder.field(builder.use("jar"), "args_type")),
                            ),
                        ),
                        (
                            "__error",
                            builder.lower(builder.field(builder.use("cf"), "error_type")),
                            builder.module_builder.panic(
                                builder.concatenate(
                                    builder.string("java: the jar failed to encode: "),
                                    builder.call(
                                        builder.lower(builder.field(builder.use("ibd"), "error", "text")),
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


def module(builder):
    statements = []
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, statements)
    statements.append(builder.let("errs", builder.import_local("errs", errs.FILE)))
    statements.append(builder.let("cf", builder.import_local("cf", class_file.FILE)))
    statements.append(builder.let("asm", builder.import_local("asm", assembler.FILE)))
    statements.append(builder.let("jar", builder.import_local("jar", jar_module.FILE)))
    statements.append(builder.let("zr", builder.import_local("zr", zip_read.FILE)))
    statements.append(builder.let("ibd", builder.import_local("ibd", "inarybay_dynamic.atz")))
    statements.append(builder.let("definer", builder.define()))
    statements.append(builder.option_type_let())
    library = Library(builder, "java", "java")
    shorthands = JavaShorthands(builder, library)
    records(builder, library, shorthands, statements)
    # the record types, bound for bodies (`<name>_r_t`)
    for name in [
        "vfield",
        "vmethod",
        "vclass",
        "vslot",
        "vlabel",
        "vparam",
        "vland_cls",
        "vland_parent",
        "vus_cls",
        "vus_fn",
    ]:
        statements.append(builder.let(name + "_r_t", library.record_type(name)))
    objects(builder, library, shorthands, statements)
    jar_objects(builder, statements, shorthands)
    statements.append(
        builder.let("target_obj_t", object_type(builder, "vtarget"))
    )  # the target's type, named for target_mb's shared helpers
    host_functions(builder, library, shorthands, statements)
    define_types(builder, statements, shorthands)
    define_declarations(builder, statements, shorthands)
    define_jar(builder, statements, shorthands)
    target_implementation(builder, statements, shorthands)
    module_methods(builder, statements, shorthands)
    definition_functions(builder, statements, shorthands)
    jar_functions(builder, statements, shorthands)
    statements.append(builder.let("java_b", builder.define_function(builder.use("definer"), "java")))
    statements.append(
        builder.function_implementation(
            builder.use("java_b"),
            builder.tuple(),
            builder.option_type_some(object_type(builder, "vmod")),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    *module_new_statements(builder, target_builder.fresh_unique(builder)),
                    builder.return_(builder.use("m")),
                )
            ),
        )
    )
    statements.append(builder.finish(builder.use("definer")))
    inner_exports = [
        entry("new", builder.field(builder.use("java_b"), "func")),
        entry("module_type", object_type(builder, "vmod")),
    ]
    for _, object_name in TYPE_EXPORTS:
        inner_exports.append(entry(object_name + "_new", builder.field(builder.use(object_name), "new")))
    for object_name in ["java_throw", "java_panic"]:
        inner_exports.append(entry(object_name + "_new", builder.field(builder.use(object_name), "new")))
    for kind in DEFINITION_KINDS + JAR_KINDS:
        inner_exports.append(entry(kind, builder.field(builder.use(kind + "_b"), "func")))
    for _, host_name in DEPENDENCY_FUNCTIONS:
        inner_exports.append(entry(host_name, builder.use(host_name)))
    for name in HOST_FUNCTIONS:
        inner_exports.append(entry(name, builder.use(name)))
    for name, path in JAR_ERROR:
        inner_exports.append(entry(name, builder.field(builder.use("zr"), *path)))
    statements.append(builder.return_(builder.record(*inner_exports)))

    # the host-facing level: the types instantiated, the module object
    host_statements = []
    host_statements.append(builder.let("k", builder.lower(builder.module_builder.sequence(statements))))
    exported = []
    for name, object_name in TYPE_EXPORTS:
        exported.append(name)
        host_statements.append(
            builder.let(
                name,
                builder.module_builder.as_(
                    builder.call(builder.field(builder.use("k"), object_name + "_new"), builder.tuple()),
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
                    builder, builder.call(builder.field(builder.use("k"), object_name + "_new"), builder.tuple())
                ),
            )
        )
    for kind in DEFINITION_KINDS + JAR_KINDS:
        exported.append(kind)
        host_statements.append(builder.let(kind, builder.field(builder.use("k"), kind)))
    for name, host_name in DEPENDENCY_FUNCTIONS:
        exported.append(name)
        host_statements.append(builder.let(name, builder.field(builder.use("k"), host_name)))
    for name in HOST_FUNCTIONS + [name for name, _ in JAR_ERROR]:
        exported.append(name)
        host_statements.append(builder.let(name, builder.field(builder.use("k"), name)))
    host_statements.append(builder.let("definer", builder.define()))
    host_statements.append(builder.option_type_let())
    host_statements.append(builder.let("module_object", builder.define_object(builder.use("definer"), "java module")))
    host_statements.append(
        builder.object_implementation(
            builder.use("module_object"), builder.record(entry("m", builder.field(builder.use("k"), "module_type")))
        )
    )
    host_statements.append(
        builder.method_implementation(
            builder.use("module_object"),
            "run",
            builder.module_builder.types_expr(),
            builder.option_type_some(eresult_code_value_type(builder)),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "m"), "run", builder.use("arg"))),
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
            builder.stage(builder.call_method(inner_field(builder, "m"), "app", builder.tuple())),
        )
    )
    host_statements.append(
        builder.method_implementation(
            builder.use("module_object"),
            "m",
            builder.tuple(),
            builder.option_type_some(builder.field(builder.use("k"), "module_type")),
            builder.module_builder.option_none_type(),
            builder.stage(inner_field(builder, "m")),
        )
    )
    host_statements.append(builder.let("java_b", builder.define_function(builder.use("definer"), "java")))
    host_statements.append(
        builder.function_implementation(
            builder.use("java_b"),
            builder.tuple(),
            builder.option_type_some(builder.field(builder.use("module_object"), "type")),
            builder.module_builder.option_none_type(),
            builder.stage(
                construct_with(
                    builder,
                    "module_object",
                    builder.record(
                        entry("m", builder.call(builder.field(builder.lower_use("k"), "new"), builder.tuple()))
                    ),
                )
            ),
        )
    )
    host_statements.append(builder.finish(builder.use("definer")))
    host_exports = [
        entry("new", builder.field(builder.use("java_b"), "func")),
        entry("module_type", builder.field(builder.use("module_object"), "type")),
    ]
    for name in exported:
        host_exports.append(entry(name, builder.use(name)))
    host_statements.append(builder.return_(builder.record(*host_exports)))

    top = [builder.let("k", builder.lower(builder.module_builder.sequence(host_statements)))]
    exports = [entry(name, builder.field(builder.use("k"), name)) for name in ["new", "module_type"] + exported]
    top.append(builder.return_(builder.record(*exports)))
    return top
