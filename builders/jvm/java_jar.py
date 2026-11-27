"""Jar dependencies of the java target: `java.jar{bytes}` (a host function over the bytes of a jar, called inside a
lowered block so its result is a constant: an `eval.value` lifts as itself) yields the jar as a constant of its own type
(`type_jar` is an object that is its own type, `self_type`, answering `field` and `bind` at compile time).
`deps."pkg/Cls"` (a string key: the JVM internal name) finds `pkg/Cls.class` in the archive, decodes it
(jvm_class_file.atz over zip_reader.atz) and yields the class view, a constant of its own type `type_jar_class` whose
fields are `type` (the host type: a `host_class`, or a `host_interface` when the class file is an interface), `new`
(`type_jar_constructors`: the constructor of a descriptor key, `deps."pkg/Cls".new."(I)V"`, a `host_new`) and `static`
(`type_jar_statics`: a static method or field by its key, `static_fn`/`static_iface_fn`/`static_field`). A missing class
entry, a key that is not a string and a member the class has not are captured errors naming what was asked. Members are
the public ones only (protected, private, package-private, synthetic and bridge members and `<clinit>` are skipped: the
target cannot extend a host class, so application code could never legally reach a protected member); the instance
methods and fields of the type merge those its superclasses and interfaces within the jar declare (`sub.baseMethod()`
resolves as in Java, invoked through the type's own class), the static members are the class's own: a static method of
an interface is a `java_static` with `is_interface` set (its `invokestatic` holds an `InterfaceMethodref`), a static
field of an interface a plain `getstatic`. Every member is keyed by its qualified key: a method by name + descriptor
(`add(I)I`), a field by `name:descriptor` (`count:I`), and by its plain name too when it is the only member of that name
in its set (methods and fields together; statics apart; a plain lookup of an overloaded name is a captured error naming
the qualified keys). Descriptor types map to the target's types (primitives, `java/lang/String` -> `string`, arrays,
classes of the jar decoded recursively, any other class a member-less host class memoized per jar; generics erased); a
method's `Exceptions` attribute makes its type `fn_throws` (one exception: that type; several: `java/lang/Throwable`).
Supers and interfaces named in a class resolve through the jar when present, feeding the application's class hierarchy
for frame joins.

The jar is one unit (`java_unit_spec` `jar`): every type decoded from it carries the unit, recorded by the uses of its
members, constructors, `is`/`cast` and statics, so `app` ships the jar's entries only when something reached it
(`fat_jar_stmts`: the entries verbatim, directories, the manifest and signature files left out, a duplicate path a
compile error).

`java.maven_url{group, artifact, version}` is the repo1 URL of a Maven artifact's jar
(`https://repo1.maven.org/maven2/<group with / for .>/<artifact>/<version>/<artifact>-<version>.jar`) and
`java.maven{group, artifact, version, sha256}` the `source.remote.http` spec over it with the hex `sha256` digest, for
`open` (the handle's bytes go to `java.jar`); neither resolves anything: the transitive closure and the hashes are
produced outside (a lockfile of coordinates).

Limits: members inherited from classes outside the jar (the JDK) are not reachable through the jar's type (`cast` to a
hand-declared host type for those); protected members return when the target can extend host classes; a jar's
`java/lang/Object` and other foreign names are distinct types from a hand-declared `host_class` of the same name."""

from .. import target_builder
from ..source_builder import entry
from ..target_builder import (
    argument,
    aspect_call,
    accessor,
    aspect_interface,
    aspect_id,
    body,
    define_interface,
    define_object,
    error_code_value,
    has_aspect,
    inner_field,
    loc,
    loc_type,
    lowered_object_type,
    lower_use,
    method,
    construct,
    outer,
    reinterpret,
    return_method,
    self_type,
    string_type,
    object_type,
    eval_type,
    xx,
)
from .assembler_tables import ACCESS
from .java_core import (
    TARGET,
    THROWABLE,
    descriptor_of,
    empty_needs,
    function_type_of,
    host_call,
    return_type_object,
    return_wrapper,
    staged_constant,
    unit_of,
)
from .java_declarations import member_type, members_type, named_hint
from .java_types import java_array_type, java_string_type

PUBLIC = ACCESS["public"]
STATIC = ACCESS["static"]
INTERFACE = ACCESS["interface"]
HIDDEN = ACCESS["bridge"] | ACCESS["synthetic"]
PRIMITIVES = {
    "B": "type_byte",
    "C": "type_char",
    "D": "type_double",
    "F": "type_float",
    "I": "type_int",
    "J": "type_long",
    "S": "type_short",
    "Z": "type_bool",
    "V": "type_void",
}
STRING = "java/lang/String"
MANIFEST = "META-INF/MANIFEST.MF"
META_INF = "META-INF/"
SIGNATURES = [".SF", ".RSA", ".DSA", ".EC"]
JAR_KINDS = ["maven_url", "maven"]
VIEW_OBJECTS = [
    ("type_jar_class", "java jar class view"),
    ("type_jar_constructors", "java jar constructors"),
    ("type_jar_statics", "java jar statics"),
]
MAVEN_REPOSITORY = "https://repo1.maven.org/maven2/"


def static_member_type(builder):
    """A static member: `is_field` for a static field (a method otherwise), `is_interface` for a method of an
    interface (the module constant `type_java_static_member`)."""
    return builder.module_builder.constant(
        "type_java_static_member",
        lambda: builder.record(
            entry("key", builder.module_builder.types_constkey()),
            entry("name", string_type(builder)),
            entry("type", eval_type(builder)),
            entry("is_field", target_builder.bool_type(builder)),
            entry("is_interface", target_builder.bool_type(builder)),
        ),
    )


def static_members_type(builder):
    return builder.list_type(static_member_type(builder))


def jar_members_type(builder):
    """A class's qualified instance members (its own and, once inherited, its supers')."""
    return builder.record(entry("methods", members_type(builder)), entry("fields", members_type(builder)))


def view_type(builder):
    """A decoded class: its host type, its constructors (keyed by descriptor) and its static members."""
    return builder.record(
        entry("type", eval_type(builder)),
        entry("constructors", members_type(builder)),
        entry("statics", static_members_type(builder)),
    )


def jar_record_type(builder):
    """A jar reached by an application, with the location of its first use."""
    return builder.record(entry("jar", lowered_object_type(builder, "type_jar")), entry("loc", loc_type(builder)))


def jar_objects(builder, statements, shorthands):
    """The jar object type and the types of its class views (`type_jar_class{jar, name}`, `type_jar_constructors{jar,
    name}`, `type_jar_statics{jar, name}`), their identity markers (`aspect_jar{id}`, `aspect_jar_view{jar_id, name}`)
    and the binding of their constants (`java_jar_binding{value}`), declared ahead of the bodies that refer to them
    (`jar_views`)."""
    define_interface(builder, statements, "aspect_jar", ("id", target_builder.unique_type(builder)))
    define_interface(
        builder,
        statements,
        "aspect_jar_view",
        ("jar_id", target_builder.unique_type(builder)),
        ("name", string_type(builder)),
    )
    define_object(
        builder,
        statements,
        "java_jar_binding",
        "java jar constant binding",
        builder.record(entry("value", builder.module_builder.eval_value())),
    )
    define_object(
        builder,
        statements,
        "type_jar",
        "java jar",
        builder.record(
            entry("id", target_builder.unique_type(builder)),
            entry("bytes", shorthands.bytes),
            entry(
                "entries",
                builder.map_type(string_type(builder), builder.field(builder.use("zip_reader"), "entry_type")),
            ),
            entry("classes", builder.map_type(string_type(builder), eval_type(builder))),
            entry("views", builder.map_type(string_type(builder), view_type(builder))),
            entry("supers", builder.map_type(string_type(builder), string_type(builder))),
            entry("parents", builder.map_type(string_type(builder), builder.list_type(string_type(builder)))),
            entry("members", builder.map_type(string_type(builder), jar_members_type(builder))),
            entry("pending", builder.list_type(string_type(builder))),
            entry("unit", builder.call(builder.module_builder.types_option(), object_type(builder, "java_unit"))),
        ),
    )
    for object_name, descriptor in VIEW_OBJECTS:
        define_object(
            builder,
            statements,
            object_name,
            descriptor,
            builder.record(entry("jar", object_type(builder, "type_jar")), entry("name", string_type(builder))),
        )


def _bit(builder, flags, mask):
    return builder.not_(
        builder.equal(builder.module_builder.operator_and(flags, builder.int_of(mask)), builder.int_of(0))
    )


def _imported(builder, flags):
    """Whether a member with the access flags `flags` is imported: public, not synthetic or bridge."""
    return target_builder.and_bool(builder, _bit(builder, flags, PUBLIC), builder.not_(_bit(builder, flags, HIDDEN)))


def _string_bytes(builder, text):
    """The UTF-8 bytes of the string `text` as a `list(byte)`."""
    return builder.call(
        builder.eval_builtin("bytes_to_list"), builder.call(builder.module_builder.eval_str_utf8(), text)
    )


def _byte_at(builder, bytes_, i):
    return builder.call_method(builder.call_method(bytes_, "get", i), "wrap", builder.module_builder.types_int())


def _bytes_match(builder, bytes_, text, from_end):
    """Whether `bytes_` (a `list(byte)`) starts (`from_end` false) or ends with the ASCII `text`."""
    text_length = len(text)
    bytes_length = builder.field(bytes_, "len")
    condition = builder.module_builder.operator_ge(bytes_length, builder.int_of(text_length))
    for offset, character in enumerate(text):
        position = (
            builder.module_builder.operator_sub(bytes_length, builder.int_of(text_length - offset))
            if from_end
            else builder.int_of(offset)
        )
        condition = target_builder.and_bool(
            builder, condition, builder.equal(_byte_at(builder, bytes_, position), builder.int_of(ord(character)))
        )
    return condition


def _name_count(builder, label, name, lists):
    """The number of members of `lists` named `name`."""
    count = builder.use(label + "_count")
    return builder.module_builder.labeled(
        label,
        builder.sequence(
            builder.let(label + "_count", builder.int_of(0)),
            *[
                builder.foreach(
                    members,
                    label + "_member",
                    builder.if_only(
                        builder.equal(builder.field(builder.use(label + "_member"), "name"), name),
                        builder.increment(count),
                    ),
                )
                for members in lists
            ],
            builder.module_builder.return_to(label, count),
        ),
    )


def _with_plain(builder, label, out, own, lists, element_type, plain_of):
    """Statements binding `out`: the members `own` and, for each whose name is unique across `lists`, its plain-key
    twin `plain_of(member)`."""
    plain_member = builder.use(label + "_plain")
    return [
        builder.let(out, builder.list_new(element_type)),
        builder.foreach(
            own, label + "_copied", target_builder.push(builder, builder.use(out), builder.use(label + "_copied"))
        ),
        builder.foreach(
            own,
            label + "_plain",
            builder.if_only(
                builder.equal(
                    _name_count(builder, label + "_key_count", builder.field(plain_member, "name"), lists),
                    builder.int_of(1),
                ),
                target_builder.push(builder, builder.use(out), plain_of(plain_member)),
            ),
        ),
    ]


def _plain_member(builder, member):
    return builder.record(
        entry(
            "key", builder.module_builder.as_(builder.field(member, "name"), builder.module_builder.types_constkey())
        ),
        entry("name", builder.field(member, "name")),
        entry("type", builder.field(member, "type")),
    )


def _plain_static_member(builder, member):
    return builder.record(
        entry(
            "key", builder.module_builder.as_(builder.field(member, "name"), builder.module_builder.types_constkey())
        ),
        entry("name", builder.field(member, "name")),
        entry("type", builder.field(member, "type")),
        entry("is_field", builder.field(member, "is_field")),
        entry("is_interface", builder.field(member, "is_interface")),
    )


def _key_in(builder, members, key):
    return builder.field(
        target_builder.member_find(
            builder, members, member_type(builder), lambda member: builder.field(member, "key"), key
        ),
        "is_some",
    )


def define_jar(builder, statements, shorthands):
    """The jar object's methods (`load`: a class decoded at its first use, memoized) and `host_jar_skip`."""

    def zip_reader_field(*fields):
        return builder.lower(builder.field(builder.use("zip_reader"), *fields))

    def class_file_field(*fields):
        return builder.lower(builder.field(builder.use("class_file"), *fields))

    int_type = builder.module_builder.types_int()
    byte_type = builder.module_builder.types_byte()
    option_type = builder.call(builder.module_builder.types_option(), eval_type(builder))
    eresult_type = builder.call(builder.module_builder.types_eresult(), eval_type(builder))
    unit_type = builder.tuple()
    context_fields = [entry("xx", builder.types_expr_context()), entry("loc", loc_type(builder))]
    entries = inner_field(builder, "entries")
    classes = inner_field(builder, "classes")
    views = inner_field(builder, "views")

    def wrap(value):
        return builder.call_method(value, "wrap", int_type)

    def class_file_name(name):
        return builder.concatenate(name, builder.string(".class"))

    def self_call(method_name, **fields):
        """A call of this object's method `method_name` with the arguments `fields` after the body's `xx` and
        `loc`."""
        return builder.call_method(
            outer(builder),
            method_name,
            builder.record(
                entry("xx", argument(builder, "xx")),
                entry("loc", argument(builder, "loc")),
                *[entry(key, value) for key, value in fields.items()],
            ),
        )

    def check(result):
        """The eresult(()) `res` checked: its errors leave the body (an eresult method) with them."""
        return builder.match_eresult(
            result,
            "__result_value",
            builder.sequence(),
            return_method(builder, builder.eresult_errors(builder.use("__result_type"), builder.use("__result_value"))),
        )

    def ok(result_type, value):
        return return_method(builder, builder.eresult_ok(result_type, value))

    def utf8_at(pool, index):
        return builder.call(class_file_field("attribute", "utf8_at"), builder.tuple(pool, index))

    def class_name(pool, index):
        """The name of the `Class` pool entry at `index` (a ushort)."""
        return utf8_at(
            pool,
            shorthands.match(
                builder.call(class_file_field("attribute", "entry_at"), builder.tuple(pool, wrap(index))),
                "__class_entry",
                [("Class", builder.use("__class_entry"))],
                builder.module_builder.panic(builder.string("java jar: a class reference is not a Class entry")),
            ),
        )

    # --- the jar ---
    accessor(builder, statements, "type_jar", "id", target_builder.unique_type(builder))
    accessor(builder, statements, "type_jar", "bytes", shorthands.bytes)
    accessor(
        builder,
        statements,
        "type_jar",
        "entries",
        builder.map_type(string_type(builder), builder.field(builder.use("zip_reader"), "entry_type")),
    )
    accessor(builder, statements, "type_jar", "supers", builder.map_type(string_type(builder), string_type(builder)))
    # unit(loc): the jar's unit, made at the first class access
    method(
        builder,
        statements,
        "type_jar",
        "unit",
        loc_type(builder),
        object_type(builder, "java_unit"),
        body(
            builder,
            builder.match_of(
                inner_field(builder, "unit"),
                "__unit",
                None,
                entry("some", return_method(builder, builder.use("__unit"))),
                entry("none", builder.sequence()),
            ),
            builder.let(
                "__new_unit",
                unit_of(
                    builder,
                    shorthands,
                    target_builder.symbol_of(builder, builder.string("jar"), inner_field(builder, "id"), "$"),
                    "jar",
                    target_builder.object_value(builder, "type_jar", outer(builder)),
                    empty_needs(builder),
                    builder.use("arg"),
                ),
            ),
            builder.module_builder.set(
                inner_field(builder, "unit"),
                builder.option_some(lowered_object_type(builder, "java_unit"), builder.use("__new_unit")),
            ),
            return_method(builder, builder.use("__new_unit")),
        ),
    )
    # class_type({xx, loc, name}): the host type of the class `name`: decoded from the jar when it has the class,
    # a member-less foreign class otherwise; memoized
    method(
        builder,
        statements,
        "type_jar",
        "class_type",
        builder.record(*context_fields, entry("name", string_type(builder))),
        eresult_type,
        body(
            builder,
            builder.let("__result_type", eval_type(builder)),
            builder.let("__name", argument(builder, "name")),
            builder.if_only(
                builder.call_method(classes, "has", builder.use("__name")),
                ok(eval_type(builder), builder.call_method(classes, "get", builder.use("__name"))),
            ),
            builder.if_only(
                builder.call_method(entries, "has", class_file_name(builder.use("__name"))),
                builder.sequence(
                    check(self_call("decode", name=builder.use("__name"))),
                    ok(eval_type(builder), builder.call_method(classes, "get", builder.use("__name"))),
                ),
            ),
            builder.let(
                "__shape",
                builder.module_builder.as_(
                    construct(
                        builder,
                        "type_object",
                        entry("id", target_builder.fresh_unique(builder)),
                        entry("name", builder.use("__name")),
                        entry(
                            "host", builder.module_builder.as_(builder.boolean(True), target_builder.bool_type(builder))
                        ),
                        entry(
                            "interface",
                            builder.module_builder.as_(builder.boolean(False), target_builder.bool_type(builder)),
                        ),
                        entry("methods", builder.list_new(member_type(builder))),
                        entry("fields", builder.list_new(member_type(builder))),
                        entry("unit", builder.option_none(lowered_object_type(builder, "java_unit"))),
                    ),
                    eval_type(builder),
                ),
            ),
            builder.call_method(classes, "put", builder.tuple(builder.use("__name"), builder.use("__shape"))),
            ok(eval_type(builder), builder.use("__shape")),
        ),
    )
    # descriptor_type({xx, loc, descriptor, at}): the type the descriptor bytes `descriptor` hold at `at`, and where it
    # ends
    descriptor_type_type = builder.record(entry("type", eval_type(builder)), entry("end", int_type))
    eresult_descriptor_type = builder.call(builder.module_builder.types_eresult(), descriptor_type_type)
    fail_descriptor_type = target_builder.fail_eresult(builder, descriptor_type_type, argument(builder, "loc"))
    descriptor_bytes, position = builder.use("__descriptor_bytes"), builder.use("__position")
    primitive_arms = [
        builder.if_only(
            builder.equal(builder.use("__character"), builder.int_of(ord(character))),
            ok(
                descriptor_type_type,
                builder.record(
                    entry(
                        "type",
                        builder.module_builder.as_(
                            target_builder.construct_with(builder, object_name, builder.tuple()), eval_type(builder)
                        ),
                    ),
                    entry("end", builder.module_builder.operator_add(position, builder.int_of(1))),
                ),
            ),
        )
        for character, object_name in PRIMITIVES.items()
    ]
    method(
        builder,
        statements,
        "type_jar",
        "descriptor_type",
        builder.record(*context_fields, entry("descriptor", builder.list_type(byte_type)), entry("at", int_type)),
        eresult_descriptor_type,
        body(
            builder,
            builder.let("__result_type", descriptor_type_type),
            builder.let("__descriptor_bytes", argument(builder, "descriptor")),
            builder.let("__position", argument(builder, "at")),
            builder.if_only(
                builder.module_builder.operator_ge(position, builder.field(descriptor_bytes, "len")),
                fail_descriptor_type("java jar: a descriptor ends early"),
            ),
            builder.let("__character", _byte_at(builder, descriptor_bytes, position)),
            *primitive_arms,
            builder.if_only(
                builder.equal(builder.use("__character"), builder.int_of(ord("["))),
                builder.sequence(
                    builder.let(
                        "__element",
                        target_builder.unwrap_method(
                            builder,
                            self_call(
                                "descriptor_type",
                                descriptor=descriptor_bytes,
                                at=builder.module_builder.operator_add(position, builder.int_of(1)),
                            ),
                            descriptor_type_type,
                        ),
                    ),
                    ok(
                        descriptor_type_type,
                        builder.record(
                            entry(
                                "type",
                                java_array_type(
                                    builder,
                                    builder.field(builder.use("__element"), "type"),
                                    descriptor_of(
                                        builder,
                                        argument(builder, "xx"),
                                        builder.field(builder.use("__element"), "type"),
                                    ),
                                ),
                            ),
                            entry("end", builder.field(builder.use("__element"), "end")),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.equal(builder.use("__character"), builder.int_of(ord("L")))),
                fail_descriptor_type("java jar: a descriptor holds an unknown type character"),
            ),
            builder.let("__name_bytes", builder.list_new(byte_type)),
            builder.let("__name_position", builder.module_builder.operator_add(position, builder.int_of(1))),
            shorthands.library.while_(
                "__name_loop",
                target_builder.and_bool(
                    builder,
                    builder.module_builder.operator_lt(
                        builder.use("__name_position"), builder.field(descriptor_bytes, "len")
                    ),
                    builder.not_(
                        builder.equal(
                            _byte_at(builder, descriptor_bytes, builder.use("__name_position")),
                            builder.int_of(ord(";")),
                        )
                    ),
                ),
                target_builder.push(
                    builder,
                    builder.use("__name_bytes"),
                    builder.call_method(descriptor_bytes, "get", builder.use("__name_position")),
                ),
                builder.increment(builder.use("__name_position")),
            ),
            builder.if_only(
                builder.module_builder.operator_ge(
                    builder.use("__name_position"), builder.field(descriptor_bytes, "len")
                ),
                fail_descriptor_type("java jar: a descriptor ends early"),
            ),
            builder.let(
                "__class_name",
                builder.match_of(
                    builder.call(builder.eval_builtin("str_from_utf8"), builder.use("__name_bytes")),
                    "__name_string",
                    None,
                    entry("some", builder.use("__name_string")),
                    entry("none", fail_descriptor_type("java jar: a descriptor holds a class name that is not UTF-8")),
                ),
            ),
            builder.let(
                "__end", builder.module_builder.operator_add(builder.use("__name_position"), builder.int_of(1))
            ),
            builder.if_only(
                builder.equal(builder.use("__class_name"), builder.string(STRING)),
                ok(
                    descriptor_type_type,
                    builder.record(entry("type", java_string_type(builder)), entry("end", builder.use("__end"))),
                ),
            ),
            ok(
                descriptor_type_type,
                builder.record(
                    entry(
                        "type",
                        target_builder.unwrap_method(
                            builder, self_call("class_type", name=builder.use("__class_name")), descriptor_type_type
                        ),
                    ),
                    entry("end", builder.use("__end")),
                ),
            ),
        ),
    )
    # function_of({xx, loc, descriptor, throws}): the function type of the method descriptor `descriptor`
    fail_type = target_builder.fail_eresult(builder, eval_type(builder), argument(builder, "loc"))
    method(
        builder,
        statements,
        "type_jar",
        "function_of",
        builder.record(*context_fields, entry("descriptor", string_type(builder)), entry("throws", option_type)),
        eresult_type,
        body(
            builder,
            builder.let("__result_type", eval_type(builder)),
            builder.let("__descriptor_bytes", _string_bytes(builder, argument(builder, "descriptor"))),
            builder.if_only(
                target_builder.or_bool(
                    builder,
                    builder.equal(builder.field(descriptor_bytes, "len"), builder.int_of(0)),
                    builder.not_(
                        builder.equal(_byte_at(builder, descriptor_bytes, builder.int_of(0)), builder.int_of(ord("(")))
                    ),
                ),
                fail_type("java jar: a method descriptor must start with ("),
            ),
            builder.let("__parameters", builder.list_new(eval_type(builder))),
            builder.let("__position", builder.int_of(1)),
            shorthands.library.while_(
                "__parameter_loop",
                target_builder.and_bool(
                    builder,
                    builder.module_builder.operator_lt(position, builder.field(descriptor_bytes, "len")),
                    builder.not_(
                        builder.equal(_byte_at(builder, descriptor_bytes, position), builder.int_of(ord(")")))
                    ),
                ),
                builder.let(
                    "__parameter_type",
                    target_builder.unwrap_method(
                        builder,
                        self_call("descriptor_type", descriptor=descriptor_bytes, at=position),
                        eval_type(builder),
                    ),
                ),
                target_builder.push(
                    builder, builder.use("__parameters"), builder.field(builder.use("__parameter_type"), "type")
                ),
                builder.module_builder.set(position, builder.field(builder.use("__parameter_type"), "end")),
            ),
            builder.if_only(
                builder.module_builder.operator_ge(position, builder.field(descriptor_bytes, "len")),
                fail_type("java jar: a method descriptor ends early"),
            ),
            builder.let(
                "__result_value",
                target_builder.unwrap_method(
                    builder,
                    self_call(
                        "descriptor_type",
                        descriptor=descriptor_bytes,
                        at=builder.module_builder.operator_add(position, builder.int_of(1)),
                    ),
                    eval_type(builder),
                ),
            ),
            ok(
                eval_type(builder),
                function_type_of(
                    builder,
                    argument(builder, "xx"),
                    builder.use("__parameters"),
                    builder.field(builder.use("__result_value"), "type"),
                    argument(builder, "throws"),
                ),
            ),
        ),
    )
    # member_type({xx, loc, descriptor}): the type of a field descriptor
    method(
        builder,
        statements,
        "type_jar",
        "member_type",
        builder.record(*context_fields, entry("descriptor", string_type(builder))),
        eresult_type,
        body(
            builder,
            builder.let("__result_type", eval_type(builder)),
            builder.let("__descriptor_bytes", _string_bytes(builder, argument(builder, "descriptor"))),
            builder.let(
                "__result_value",
                target_builder.unwrap_method(
                    builder,
                    self_call("descriptor_type", descriptor=descriptor_bytes, at=builder.int_of(0)),
                    eval_type(builder),
                ),
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.field(builder.use("__result_value"), "end"), builder.field(descriptor_bytes, "len")
                    )
                ),
                fail_type("java jar: a field descriptor has trailing characters"),
            ),
            ok(eval_type(builder), builder.field(builder.use("__result_value"), "type")),
        ),
    )
    # decode({xx, loc, name}): the class `name` (an entry of the jar) decoded: its shell memoized first (cycles end
    # there), its supers and interfaces resolved, its own members typed; queued for `inherit`
    eresult_unit = target_builder.empty_eresult_type(builder)
    fail_unit = target_builder.fail_eresult(builder, unit_type, argument(builder, "loc"))
    decoded_name = builder.use("__name")
    class_read = builder.use("__class_read")
    pool = builder.use("__pool")

    def jar_error(text):
        return fail_unit(
            builder.concatenate(builder.string("java jar: "), decoded_name, builder.string(".class: "), text)
        )

    def resolve_parent(name_value):
        """Statements resolving a super or interface `name_v` of the class through the jar when it has it."""
        return builder.if_only(
            builder.call_method(entries, "has", class_file_name(name_value)),
            builder.sequence(
                check(self_call("class_type", name=name_value)),
                target_builder.push(builder, builder.use("__parents"), name_value),
            ),
        )

    def member(key, name_value, type_value):
        return builder.record(
            entry("key", builder.module_builder.as_(key, builder.module_builder.types_constkey())),
            entry("name", name_value),
            entry("type", type_value),
        )

    def smember(key, name_value, type_value, is_field, is_interface):
        return builder.record(
            entry("key", builder.module_builder.as_(key, builder.module_builder.types_constkey())),
            entry("name", name_value),
            entry("type", type_value),
            entry("is_field", builder.module_builder.as_(builder.boolean(is_field), target_builder.bool_type(builder))),
            entry("is_interface", is_interface),
        )

    class_method = builder.use("__method")
    class_field = builder.use("__field")
    method(
        builder,
        statements,
        "type_jar",
        "decode",
        builder.record(*context_fields, entry("name", string_type(builder))),
        eresult_unit,
        body(
            builder,
            builder.let("__result_type", unit_type),
            builder.let("__name", argument(builder, "name")),
            builder.let("__unit", builder.call_method(outer(builder), "unit", argument(builder, "loc"))),
            builder.let(
                "__class_bytes",
                builder.module_builder.try_catch_finally(
                    builder.call(
                        zip_reader_field("entry_bytes"),
                        builder.tuple(
                            inner_field(builder, "bytes"),
                            builder.call_method(entries, "get", class_file_name(decoded_name)),
                        ),
                    ),
                    (
                        "__zip_error",
                        zip_reader_field("error", "type"),
                        jar_error(builder.call(zip_reader_field("error", "text"), builder.use("__zip_error"))),
                    ),
                    None,
                ),
            ),
            builder.let(
                "__class_read",
                builder.module_builder.try_catch_finally(
                    builder.call(class_file_field("read_class"), builder.use("__class_bytes")),
                    (
                        "__error",
                        class_file_field("error_type"),
                        jar_error(
                            builder.call(
                                builder.lower(builder.field(builder.use("inarybay_dynamic"), "error", "text")),
                                builder.use("__error"),
                            )
                        ),
                    ),
                    None,
                ),
            ),
            builder.let("__pool", builder.field(class_read, "constant_pool")),
            builder.let("__is_interface", _bit(builder, wrap(builder.field(class_read, "access_flags")), INTERFACE)),
            builder.let(
                "__shape",
                builder.module_builder.as_(
                    construct(
                        builder,
                        "type_object",
                        entry("id", target_builder.fresh_unique(builder)),
                        entry("name", decoded_name),
                        entry(
                            "host", builder.module_builder.as_(builder.boolean(True), target_builder.bool_type(builder))
                        ),
                        entry("interface", builder.use("__is_interface")),
                        entry("methods", builder.list_new(member_type(builder))),
                        entry("fields", builder.list_new(member_type(builder))),
                        entry(
                            "unit",
                            builder.option_some(lowered_object_type(builder, "java_unit"), builder.use("__unit")),
                        ),
                    ),
                    eval_type(builder),
                ),
            ),
            builder.call_method(classes, "put", builder.tuple(decoded_name, builder.use("__shape"))),
            # the hierarchy: the superclass (recorded for frame joins), the interfaces; those in the jar decoded
            builder.let("__parents", builder.list_new(string_type(builder))),
            builder.if_only(
                builder.not_(builder.equal(wrap(builder.field(class_read, "super_class")), builder.int_of(0))),
                builder.sequence(
                    builder.let("__super_name", class_name(pool, builder.field(class_read, "super_class"))),
                    builder.call_method(
                        inner_field(builder, "supers"), "put", builder.tuple(decoded_name, builder.use("__super_name"))
                    ),
                    resolve_parent(builder.use("__super_name")),
                ),
            ),
            builder.foreach(
                builder.field(class_read, "interfaces"),
                "__interface_index",
                builder.sequence(
                    builder.let("__interface_name", class_name(pool, builder.use("__interface_index"))),
                    resolve_parent(builder.use("__interface_name")),
                ),
            ),
            builder.call_method(
                inner_field(builder, "parents"), "put", builder.tuple(decoded_name, builder.use("__parents"))
            ),
            target_builder.push(builder, inner_field(builder, "pending"), decoded_name),
            # the members
            builder.let("__methods", builder.list_new(member_type(builder))),
            builder.let("__fields", builder.list_new(member_type(builder))),
            builder.let("__constructors", builder.list_new(member_type(builder))),
            builder.let("__statics", builder.list_new(static_member_type(builder))),
            builder.foreach(
                builder.field(class_read, "methods"),
                "__method",
                builder.sequence(
                    builder.let("__method_flags", wrap(builder.field(class_method, "access_flags"))),
                    builder.let("__method_name", utf8_at(pool, builder.field(class_method, "name_index"))),
                    builder.if_only(
                        target_builder.and_bool(
                            builder,
                            _imported(builder, builder.use("__method_flags")),
                            builder.not_(builder.equal(builder.use("__method_name"), builder.string("<clinit>"))),
                        ),
                        builder.sequence(
                            builder.let(
                                "__method_descriptor", utf8_at(pool, builder.field(class_method, "descriptor_index"))
                            ),
                            builder.let("__throws", builder.option_none(eval_type(builder))),
                            builder.foreach(
                                builder.field(class_method, "attributes"),
                                "__attribute",
                                builder.sequence(
                                    builder.let(
                                        "__attribute_body",
                                        builder.module_builder.try_catch_finally(
                                            builder.call(
                                                class_file_field("attribute", "attribute_decode"),
                                                builder.tuple(pool, builder.use("__attribute")),
                                            ),
                                            (
                                                "__attribute_error",
                                                class_file_field("error_type"),
                                                jar_error(
                                                    builder.call(
                                                        builder.lower(
                                                            builder.field(
                                                                builder.use("inarybay_dynamic"), "error", "text"
                                                            )
                                                        ),
                                                        builder.use("__attribute_error"),
                                                    )
                                                ),
                                            ),
                                            None,
                                        ),
                                    ),
                                    shorthands.match(
                                        builder.use("__attribute_body"),
                                        "__exceptions_attribute",
                                        [
                                            (
                                                "Exceptions",
                                                builder.sequence(
                                                    builder.let(
                                                        "__exceptions",
                                                        builder.field(
                                                            builder.use("__exceptions_attribute"), "value", "exceptions"
                                                        ),
                                                    ),
                                                    builder.if_only(
                                                        builder.equal(
                                                            builder.field(builder.use("__exceptions"), "len"),
                                                            builder.int_of(1),
                                                        ),
                                                        builder.module_builder.set(
                                                            builder.use("__throws"),
                                                            builder.option_some(
                                                                eval_type(builder),
                                                                target_builder.unwrap_method(
                                                                    builder,
                                                                    self_call(
                                                                        "class_type",
                                                                        name=class_name(
                                                                            pool,
                                                                            builder.call_method(
                                                                                builder.use("__exceptions"),
                                                                                "get",
                                                                                builder.int_of(0),
                                                                            ),
                                                                        ),
                                                                    ),
                                                                    unit_type,
                                                                ),
                                                            ),
                                                        ),
                                                    ),
                                                    builder.if_only(
                                                        builder.module_builder.operator_gt(
                                                            builder.field(builder.use("__exceptions"), "len"),
                                                            builder.int_of(1),
                                                        ),
                                                        builder.module_builder.set(
                                                            builder.use("__throws"),
                                                            builder.option_some(
                                                                eval_type(builder),
                                                                target_builder.unwrap_method(
                                                                    builder,
                                                                    self_call(
                                                                        "class_type", name=builder.string(THROWABLE)
                                                                    ),
                                                                    unit_type,
                                                                ),
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            )
                                        ],
                                        builder.sequence(),
                                    ),
                                ),
                            ),
                            builder.let(
                                "__function_type",
                                target_builder.unwrap_method(
                                    builder,
                                    self_call(
                                        "function_of",
                                        descriptor=builder.use("__method_descriptor"),
                                        throws=builder.use("__throws"),
                                    ),
                                    unit_type,
                                ),
                            ),
                            builder.if_else(
                                builder.equal(builder.use("__method_name"), builder.string("<init>")),
                                target_builder.push(
                                    builder,
                                    builder.use("__constructors"),
                                    member(
                                        builder.use("__method_descriptor"),
                                        builder.use("__method_descriptor"),
                                        builder.use("__function_type"),
                                    ),
                                ),
                                builder.if_else(
                                    _bit(builder, builder.use("__method_flags"), STATIC),
                                    target_builder.push(
                                        builder,
                                        builder.use("__statics"),
                                        smember(
                                            builder.concatenate(
                                                builder.use("__method_name"), builder.use("__method_descriptor")
                                            ),
                                            builder.use("__method_name"),
                                            builder.use("__function_type"),
                                            False,
                                            builder.use("__is_interface"),
                                        ),
                                    ),
                                    target_builder.push(
                                        builder,
                                        builder.use("__methods"),
                                        member(
                                            builder.concatenate(
                                                builder.use("__method_name"), builder.use("__method_descriptor")
                                            ),
                                            builder.use("__method_name"),
                                            builder.use("__function_type"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                builder.field(class_read, "fields"),
                "__field",
                builder.sequence(
                    builder.let("__field_flags", wrap(builder.field(class_field, "access_flags"))),
                    builder.if_only(
                        _imported(builder, builder.use("__field_flags")),
                        builder.sequence(
                            builder.let("__field_name", utf8_at(pool, builder.field(class_field, "name_index"))),
                            builder.let(
                                "__field_descriptor", utf8_at(pool, builder.field(class_field, "descriptor_index"))
                            ),
                            builder.let(
                                "__field_key",
                                builder.concatenate(
                                    builder.use("__field_name"), builder.string(":"), builder.use("__field_descriptor")
                                ),
                            ),
                            builder.let(
                                "__function_type",
                                target_builder.unwrap_method(
                                    builder,
                                    self_call("member_type", descriptor=builder.use("__field_descriptor")),
                                    unit_type,
                                ),
                            ),
                            builder.if_else(
                                _bit(builder, builder.use("__field_flags"), STATIC),
                                target_builder.push(
                                    builder,
                                    builder.use("__statics"),
                                    smember(
                                        builder.use("__field_key"),
                                        builder.use("__field_name"),
                                        builder.use("__function_type"),
                                        True,
                                        builder.module_builder.as_(
                                            builder.boolean(False), target_builder.bool_type(builder)
                                        ),
                                    ),
                                ),
                                target_builder.push(
                                    builder,
                                    builder.use("__fields"),
                                    member(
                                        builder.use("__field_key"),
                                        builder.use("__field_name"),
                                        builder.use("__function_type"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.call_method(
                inner_field(builder, "members"),
                "put",
                builder.tuple(
                    decoded_name,
                    builder.record(
                        entry("methods", builder.use("__methods")), entry("fields", builder.use("__fields"))
                    ),
                ),
            ),
            *_with_plain(
                builder,
                "__statics_plain",
                "__plain_statics",
                builder.use("__statics"),
                [builder.use("__statics")],
                static_member_type(builder),
                lambda static_member: _plain_static_member(builder, static_member),
            ),
            builder.call_method(
                views,
                "put",
                builder.tuple(
                    decoded_name,
                    builder.record(
                        entry("type", builder.use("__shape")),
                        entry("constructors", builder.use("__constructors")),
                        entry("statics", builder.use("__plain_statics")),
                    ),
                ),
            ),
            ok(unit_type, builder.tuple()),
        ),
    )
    # inherit(()): the classes decoded since the last access complete their instance members with their parents'
    # (queued parents first, so a parent's merged members are final when its subclass merges them), then get
    # their plain keys and their members set
    pending_name = builder.use("__pending_name")
    statements.append(
        builder.method_implementation(
            builder.use("type_jar"),
            "inherit",
            builder.tuple(),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    builder.foreach(
                        inner_field(builder, "pending"),
                        "__pending_name",
                        builder.sequence(
                            builder.let(
                                "__own", builder.call_method(inner_field(builder, "members"), "get", pending_name)
                            ),
                            builder.let("__queued_methods", builder.list_new(member_type(builder))),
                            builder.let("__queued_fields", builder.list_new(member_type(builder))),
                            builder.foreach(
                                builder.field(builder.use("__own"), "methods"),
                                "__own_method",
                                target_builder.push(
                                    builder, builder.use("__queued_methods"), builder.use("__own_method")
                                ),
                            ),
                            builder.foreach(
                                builder.field(builder.use("__own"), "fields"),
                                "__own_field",
                                target_builder.push(
                                    builder, builder.use("__queued_fields"), builder.use("__own_field")
                                ),
                            ),
                            builder.foreach(
                                builder.call_method(inner_field(builder, "parents"), "get", pending_name),
                                "__parents",
                                builder.sequence(
                                    builder.let(
                                        "__parent_members",
                                        builder.call_method(
                                            inner_field(builder, "members"), "get", builder.use("__parents")
                                        ),
                                    ),
                                    builder.foreach(
                                        builder.field(builder.use("__parent_members"), "methods"),
                                        "__inherited_method",
                                        builder.if_only(
                                            builder.not_(
                                                _key_in(
                                                    builder,
                                                    builder.use("__queued_methods"),
                                                    builder.field(builder.use("__inherited_method"), "key"),
                                                )
                                            ),
                                            target_builder.push(
                                                builder,
                                                builder.use("__queued_methods"),
                                                builder.use("__inherited_method"),
                                            ),
                                        ),
                                    ),
                                    builder.foreach(
                                        builder.field(builder.use("__parent_members"), "fields"),
                                        "__inherited_field",
                                        builder.if_only(
                                            builder.not_(
                                                _key_in(
                                                    builder,
                                                    builder.use("__queued_fields"),
                                                    builder.field(builder.use("__inherited_field"), "key"),
                                                )
                                            ),
                                            target_builder.push(
                                                builder,
                                                builder.use("__queued_fields"),
                                                builder.use("__inherited_field"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            builder.call_method(
                                inner_field(builder, "members"),
                                "put",
                                builder.tuple(
                                    pending_name,
                                    builder.record(
                                        entry("methods", builder.use("__queued_methods")),
                                        entry("fields", builder.use("__queued_fields")),
                                    ),
                                ),
                            ),
                            *_with_plain(
                                builder,
                                "__methods_plain",
                                "__plain_methods",
                                builder.use("__queued_methods"),
                                [builder.use("__queued_methods"), builder.use("__queued_fields")],
                                member_type(builder),
                                lambda member: _plain_member(builder, member),
                            ),
                            *_with_plain(
                                builder,
                                "__fields_plain",
                                "__plain_fields",
                                builder.use("__queued_fields"),
                                [builder.use("__queued_methods"), builder.use("__queued_fields")],
                                member_type(builder),
                                lambda member: _plain_member(builder, member),
                            ),
                            builder.call_method(
                                reinterpret(builder, builder.call_method(classes, "get", pending_name), "type_object"),
                                "set_members",
                                builder.record(
                                    entry("methods", builder.use("__plain_methods")),
                                    entry("fields", builder.use("__plain_fields")),
                                    entry("unit", inner_field(builder, "unit")),
                                ),
                            ),
                        ),
                    ),
                    builder.module_builder.set(inner_field(builder, "pending"), builder.list_new(string_type(builder))),
                )
            ),
        )
    )
    # load({xx, loc, name}): the class `name` of the jar (an entry) decoded at its first use
    eresult_view = builder.call(builder.module_builder.types_eresult(), view_type(builder))
    fail_view = target_builder.fail_eresult(builder, view_type(builder), argument(builder, "loc"))
    method(
        builder,
        statements,
        "type_jar",
        "load",
        builder.record(*context_fields, entry("name", string_type(builder))),
        eresult_view,
        body(
            builder,
            builder.let("__result_type", view_type(builder)),
            builder.let("__name", argument(builder, "name")),
            builder.if_only(
                builder.not_(builder.call_method(views, "has", decoded_name)),
                builder.sequence(
                    builder.if_only(
                        builder.not_(builder.call_method(entries, "has", class_file_name(decoded_name))),
                        fail_view(
                            builder.concatenate(
                                builder.string("java jar: no entry "), decoded_name, builder.string(".class")
                            )
                        ),
                    ),
                    builder.match_eresult(
                        self_call("decode", name=decoded_name),
                        "__result_value",
                        builder.call_method(outer(builder), "inherit", builder.tuple()),
                        builder.sequence(
                            builder.module_builder.set(
                                inner_field(builder, "pending"), builder.list_new(string_type(builder))
                            ),
                            return_method(
                                builder, builder.eresult_errors(view_type(builder), builder.use("__result_value"))
                            ),
                        ),
                    ),
                ),
            ),
            ok(view_type(builder), builder.call_method(views, "get", decoded_name)),
        ),
    )
    # host_jar_skip(name): whether a jar entry is left out of the application: directories, the manifest, signatures
    target_builder.function_definition(
        builder, statements, TARGET, "host_jar_skip", shorthands.string_type, shorthands.bool
    )
    name_bytes = builder.use("__name_bytes")
    target_builder.function_implementation(
        builder,
        statements,
        "host_jar_skip",
        builder.module_builder.labeled(
            "__jar_string",
            builder.sequence(
                builder.let("__name_bytes", _string_bytes(builder, builder.use("arg"))),
                builder.if_only(
                    _bytes_match(builder, name_bytes, "/", True),
                    builder.module_builder.return_to(
                        "__jar_string", builder.module_builder.as_(builder.boolean(True), shorthands.bool)
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.use("arg"), builder.string(MANIFEST)),
                    builder.module_builder.return_to(
                        "__jar_string", builder.module_builder.as_(builder.boolean(True), shorthands.bool)
                    ),
                ),
                builder.if_only(
                    _bytes_match(builder, name_bytes, META_INF, False),
                    builder.sequence(
                        *[
                            builder.if_only(
                                _bytes_match(builder, name_bytes, suffix, True),
                                builder.module_builder.return_to(
                                    "__jar_string", builder.module_builder.as_(builder.boolean(True), shorthands.bool)
                                ),
                            )
                            for suffix in SIGNATURES
                        ]
                    ),
                ),
                builder.module_builder.return_to(
                    "__jar_string", builder.module_builder.as_(builder.boolean(False), shorthands.bool)
                ),
            ),
        ),
    )
    jar_views(builder, statements)


def _self_value(builder, instance):
    """The object `inst`, an object that is its own type (`self_type`), as the constant `eval.value` of that type: a
    `value_object_const` whose type and data are both `inst`, so a field access on the constant reaches the object's
    `field` aspect, which reads the object back from the value (`value_obj`)."""
    return builder.call(
        builder.eval_builtin("value_object_const"),
        builder.record(
            entry("type", builder.module_builder.as_(instance, eval_type(builder))), entry("data", instance)
        ),
    )


def _return_self(builder, object_name, bind, *fields):
    """The statement returning a fresh `obj` of `fields` (bound as `bind`) as the body's constant result."""
    return builder.sequence(
        builder.let(bind, construct(builder, object_name, *fields)),
        return_method(
            builder,
            target_builder.ok_code_value(
                builder,
                target_builder.code_value_of(
                    builder, target_builder.code_none(builder, loc(builder)), _self_value(builder, builder.use(bind))
                ),
            ),
        ),
    )


def _key_name(builder, what):
    """Statements of a `field` body binding `__kn` to the string the field key spells; another kind of key is the
    error (`what` is reached by a string key)."""
    return [
        builder.let(
            "__member_key",
            builder.match_of(
                builder.call(builder.eval_builtin("constkey_str"), argument(builder, "key")),
                "__key_string",
                None,
                entry("some", builder.use("__key_string")),
                entry(
                    "none",
                    return_method(
                        builder,
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("java jar: " + what + " is reached by a string key, not "),
                                target_builder.key_string(builder, argument(builder, "key")),
                            ),
                        ),
                    ),
                ),
            ),
        )
    ]


def jar_views(builder, statements):
    """The jar and its class views as the types of constants: `type_jar`, `type_jar_class`, `type_jar_constructors` and
    `type_jar_statics` are their own types (`self_type`), each answering `field` (the lookups: a view's object read back
    from the constant, its class loaded through the jar, memoized) and `bind` (a `java_jar_binding`, whose use yields
    the constant again); two are equal when they are of one kind over the same jar (by id) and class (by name); a value
    converts to its own type only."""

    def jar_(view):
        return builder.call_method(view, "jar", builder.tuple())

    def name_(view):
        return builder.call_method(view, "name", builder.tuple())

    other = argument(builder, "other")
    found = builder.use("__found")

    def load(jar_value, name_value):
        return builder.call_method(
            jar_value,
            "load",
            builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), entry("name", name_value)),
        )

    def self_object(object_name):
        return target_builder.value_object(
            builder, object_name, target_builder.code_value_value(builder, argument(builder, "value"))
        )

    def define(object_name, descriptor, marker, is_equal_body, field_body):
        self_type(
            builder,
            statements,
            object_name,
            descriptor,
            builder.aspect_dispatch(
                aspect_id(builder, "field"), aspect_id(builder, "bind"), lower_use(builder, marker + "_id")
            ),
            target_builder.can_cast_from_self(builder),
            target_builder.cast_from_self(builder),
            target_builder.no_cast_to(builder),
            target_builder.cast_to_panic(builder),
            is_equal_body,
        )
        statements.append(
            builder.implement_interface(
                builder.use(object_name),
                builder.module_builder.eval_aspect_bind(),
                entry(
                    "bind",
                    builder.eresult_ok(
                        builder.module_builder.types_bind_result(),
                        builder.call(
                            builder.module_builder.eval_bind_result(),
                            builder.record(
                                entry("code", target_builder.code_value_code(builder, argument(builder, "cv"))),
                                entry(
                                    "binding",
                                    construct(
                                        builder,
                                        "java_jar_binding",
                                        entry(
                                            "value", target_builder.code_value_value(builder, argument(builder, "cv"))
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            )
        )
        statements.append(
            builder.implement_interface(
                builder.use(object_name), aspect_interface(builder, "field"), entry("field", field_body)
            )
        )

    def view_eq():
        return body(
            builder,
            builder.return_(
                target_builder.and_bool(
                    builder,
                    has_aspect(builder, xx(builder), other, "aspect_jar_view"),
                    target_builder.and_bool(
                        builder,
                        builder.equal(
                            builder.call_method(inner_field(builder, "jar"), "id", builder.tuple()),
                            aspect_call(builder, xx(builder), other, "aspect_jar_view", "jar_id"),
                        ),
                        builder.equal(
                            inner_field(builder, "name"),
                            aspect_call(builder, xx(builder), other, "aspect_jar_view", "name"),
                        ),
                    ),
                )
            ),
        )

    def no_member(view, what, tail):
        return builder.return_(
            error_code_value(
                builder,
                loc(builder),
                builder.concatenate(
                    builder.string("java jar: the class "),
                    name_(view),
                    builder.string(" has no " + what + " "),
                    builder.use("__member_key"),
                    tail,
                ),
            ),
        )

    # the binding of a constant of these types: its use is the constant again, dropping it is nothing
    statements.append(
        builder.implement_interface(
            builder.use("java_jar_binding"),
            builder.module_builder.eval_binding(),
            entry(
                "use",
                target_builder.ok_code_value(
                    builder,
                    target_builder.code_value_of(
                        builder, target_builder.code_none(builder, loc(builder)), inner_field(builder, "value")
                    ),
                ),
            ),
            entry(
                "drop",
                builder.eresult_ok(
                    builder.module_builder.types_code(), target_builder.code_none(builder, loc(builder))
                ),
            ),
            entry("fork", outer(builder)),
            entry("merge", builder.eresult_ok(builder.module_builder.eval_binding(), outer(builder))),
        )
    )
    # the jar: `deps."pkg/Cls"` loads the class (decoded at its first use) and yields its view
    statements.append(
        builder.implement_interface(
            builder.use("type_jar"), object_type(builder, "aspect_jar"), entry("id", inner_field(builder, "id"))
        )
    )
    define(
        "type_jar",
        builder.string("java jar"),
        "aspect_jar",
        body(
            builder,
            builder.return_(
                target_builder.and_bool(
                    builder,
                    has_aspect(builder, xx(builder), other, "aspect_jar"),
                    builder.equal(
                        inner_field(builder, "id"), aspect_call(builder, xx(builder), other, "aspect_jar", "id")
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.let("__jar", self_object("type_jar")),
            *_key_name(builder, "a class of a jar"),
            builder.match_eresult(
                load(builder.use("__jar"), builder.use("__member_key")),
                "__result_value",
                builder.sequence(),
                return_method(
                    builder,
                    builder.eresult_errors(builder.module_builder.types_code_value(), builder.use("__result_value")),
                ),
            ),
            _return_self(
                builder,
                "type_jar_class",
                "__class_view_self",
                entry("jar", builder.use("__jar")),
                entry("name", builder.use("__member_key")),
            ),
        ),
    )
    for object_name, _ in VIEW_OBJECTS:
        accessor(builder, statements, object_name, "jar", object_type(builder, "type_jar"))
        accessor(builder, statements, object_name, "name", string_type(builder))
        statements.append(
            builder.implement_interface(
                builder.use(object_name),
                object_type(builder, "aspect_jar_view"),
                entry("jar_id", builder.call_method(inner_field(builder, "jar"), "id", builder.tuple())),
                entry("name", inner_field(builder, "name")),
            )
        )
    # the class view: `type`, `new`, `static`
    class_view = builder.use("__class_view")
    define(
        "type_jar_class",
        builder.concatenate(builder.string("java jar class "), inner_field(builder, "name")),
        "aspect_jar_view",
        view_eq(),
        body(
            builder,
            builder.let("__class_view", self_object("type_jar_class")),
            *_key_name(builder, "a member set of a class view"),
            builder.if_only(
                builder.equal(builder.use("__member_key"), builder.string("type")),
                builder.sequence(
                    builder.let(
                        "__loaded",
                        target_builder.unwrap_code_value_method(builder, load(jar_(class_view), name_(class_view))),
                    ),
                    return_type_object(builder, builder.field(builder.use("__loaded"), "type")),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("__member_key"), builder.string("new")),
                _return_self(
                    builder,
                    "type_jar_constructors",
                    "__constructors_view_self",
                    entry("jar", jar_(class_view)),
                    entry("name", name_(class_view)),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("__member_key"), builder.string("static")),
                _return_self(
                    builder,
                    "type_jar_statics",
                    "__statics_view_self",
                    entry("jar", jar_(class_view)),
                    entry("name", name_(class_view)),
                ),
            ),
            builder.return_(
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("java jar: the class view of "),
                        name_(class_view),
                        builder.string(" has no field "),
                        builder.use("__member_key"),
                        builder.string("; its fields are type, new and static"),
                    ),
                )
            ),
        ),
    )
    # the constructors: by descriptor key
    constructors_view = builder.use("__constructors_view")
    define(
        "type_jar_constructors",
        builder.concatenate(builder.string("java jar constructors of "), inner_field(builder, "name")),
        "aspect_jar_view",
        view_eq(),
        body(
            builder,
            builder.let("__constructors_view", self_object("type_jar_constructors")),
            *_key_name(builder, "a constructor"),
            builder.let(
                "__loaded",
                target_builder.unwrap_code_value_method(
                    builder, load(jar_(constructors_view), name_(constructors_view))
                ),
            ),
            builder.match_of(
                target_builder.member_find(
                    builder,
                    builder.field(builder.use("__loaded"), "constructors"),
                    member_type(builder),
                    lambda member: builder.field(member, "key"),
                    argument(builder, "key"),
                ),
                "__found",
                None,
                entry(
                    "some",
                    return_wrapper(
                        builder,
                        construct(
                            builder,
                            "type_host_new",
                            entry("class", builder.field(builder.use("__loaded"), "type")),
                            entry(
                                "parameters",
                                aspect_call(
                                    builder,
                                    xx(builder),
                                    builder.field(found, "member", "type"),
                                    "aspect_function",
                                    "parameters",
                                ),
                            ),
                        ),
                    ),
                ),
                entry("none", builder.sequence()),
            ),
            builder.let("__keys", builder.list_new(builder.module_builder.types_constkey())),
            builder.foreach(
                builder.field(builder.use("__loaded"), "constructors"),
                "__constructor",
                target_builder.push(builder, builder.use("__keys"), builder.field(builder.use("__constructor"), "key")),
            ),
            no_member(
                constructors_view,
                "constructor",
                builder.concatenate(
                    builder.string("; its constructors are keyed "),
                    target_builder.keys_joined(builder, builder.use("__keys"), ", "),
                ),
            ),
        ),
    )
    # the statics: a method or field by its qualified key, or its plain name when unique
    define(
        "type_jar_statics",
        builder.concatenate(builder.string("java jar statics of "), inner_field(builder, "name")),
        "aspect_jar_view",
        view_eq(),
        body(
            builder,
            builder.let("__constructors_view", self_object("type_jar_statics")),
            *_key_name(builder, "a static member"),
            builder.let(
                "__loaded",
                target_builder.unwrap_code_value_method(
                    builder, load(jar_(constructors_view), name_(constructors_view))
                ),
            ),
            builder.match_of(
                target_builder.member_find(
                    builder,
                    builder.field(builder.use("__loaded"), "statics"),
                    static_member_type(builder),
                    lambda static_member: builder.field(static_member, "key"),
                    argument(builder, "key"),
                ),
                "__found",
                None,
                entry(
                    "some",
                    return_wrapper(
                        builder,
                        construct(
                            builder,
                            "java_static",
                            entry("owner", name_(constructors_view)),
                            entry("name", builder.field(found, "member", "name")),
                            entry("type", builder.field(found, "member", "type")),
                            entry("is_field", builder.field(found, "member", "is_field")),
                            entry("is_interface", builder.field(found, "member", "is_interface")),
                            entry(
                                "unit",
                                builder.option_some(
                                    lowered_object_type(builder, "java_unit"),
                                    builder.call_method(jar_(constructors_view), "unit", loc(builder)),
                                ),
                            ),
                        ),
                    ),
                ),
                entry("none", builder.sequence()),
            ),
            no_member(
                constructors_view,
                "static",
                named_hint(builder, argument(builder, "key"), [builder.field(builder.use("__loaded"), "statics")]),
            ),
        ),
    )


def fat_jar_statements(builder, shorthands, jar_records, entries, application_errors):
    """Statements of `app` adding the entries of the jars `jar_records` (`jar_rec_t` values) to the application's
    `entries` verbatim (the raw data with its method, CRC and sizes): directories, the manifest and signature files
    are left out; an entry whose path another jar or a class of the application holds is a compile error (gathered
    in `apc`) at the jar's location, as is a jar whose entry cannot be read."""

    def zip_reader_field(*fields):
        return builder.lower(builder.field(builder.use("zip_reader"), *fields))

    names = builder.use("__names")
    jar_record = builder.use("__jar_record")
    zip_entry = builder.use("__entry")
    jar_entry = builder.use("__jar_entry")

    def out(loc_, message):
        return target_builder._error_out(
            builder,
            loc_,
            message,
            lambda errors: builder.foreach(
                errors, "__error", builder.push(builder.use(application_errors), builder.use("__error"))
            ),
        )

    return [
        builder.let("__names", builder.map_new(shorthands.string_type, shorthands.string_type)),
        builder.foreach(
            entries,
            "__application_entry",
            builder.call_method(
                names,
                "put",
                builder.tuple(
                    builder.field(builder.use("__application_entry"), "name"),
                    builder.field(builder.use("__application_entry"), "name"),
                ),
            ),
        ),
        builder.foreach(
            jar_records,
            "__jar_record",
            builder.sequence(
                builder.let(
                    "__jar_bytes", builder.call_method(builder.field(jar_record, "jar"), "bytes", builder.tuple())
                ),
                builder.foreach(
                    builder.call_method(builder.field(jar_record, "jar"), "entries", builder.tuple()),
                    "__jar_entry_pair",
                    builder.sequence(
                        builder.let("__entry", builder.field(builder.use("__jar_entry_pair"), "key")),
                        builder.let("__jar_entry", builder.field(builder.use("__jar_entry_pair"), "value")),
                        builder.if_only(
                            builder.not_(host_call(builder, "host_jar_skip", zip_entry)),
                            builder.if_else(
                                builder.call_method(names, "has", zip_entry),
                                out(
                                    builder.field(jar_record, "loc"),
                                    builder.concatenate(
                                        builder.string("java app: the jar entry "),
                                        zip_entry,
                                        builder.string(" is in another jar, or is a class of the application"),
                                    ),
                                ),
                                builder.sequence(
                                    builder.call_method(names, "put", builder.tuple(zip_entry, zip_entry)),
                                    builder.module_builder.try_catch_finally(
                                        builder.sequence(
                                            builder.let(
                                                "__raw",
                                                builder.call(
                                                    zip_reader_field("entry_raw"),
                                                    builder.tuple(builder.use("__jar_bytes"), jar_entry),
                                                ),
                                            ),
                                            target_builder.push(
                                                builder,
                                                entries,
                                                builder.module_builder.as_(
                                                    builder.record(
                                                        entry("name", zip_entry),
                                                        entry("method", builder.field(jar_entry, "method")),
                                                        entry("crc", builder.field(jar_entry, "crc")),
                                                        entry(
                                                            "compressed_size",
                                                            builder.field(jar_entry, "compressed_size"),
                                                        ),
                                                        entry(
                                                            "uncompressed_size",
                                                            builder.field(jar_entry, "uncompressed_size"),
                                                        ),
                                                        entry("data", builder.use("__raw")),
                                                    ),
                                                    builder.lower(builder.field(builder.use("jar"), "entry_type")),
                                                ),
                                            ),
                                        ),
                                        (
                                            "__zip_error",
                                            zip_reader_field("error", "type"),
                                            out(
                                                builder.field(jar_record, "loc"),
                                                builder.concatenate(
                                                    builder.string("java app: the jar entry "),
                                                    zip_entry,
                                                    builder.string(": "),
                                                    builder.call(
                                                        zip_reader_field("error", "text"), builder.use("__zip_error")
                                                    ),
                                                ),
                                            ),
                                        ),
                                        None,
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    ]


def _maven_url_statements(builder, specification, bind):
    """Statements binding `bind` to the repo1 URL of the jar of the Maven coordinates `arg("group")`,
    `arg("artifact")`, `arg("version")` (host strings): the group's dots become path separators."""
    byte_type = builder.module_builder.types_byte()
    return [
        builder.let("__group_bytes", builder.list_new(byte_type)),
        builder.foreach(
            _string_bytes(builder, specification("group")),
            "__group_character",
            target_builder.push(
                builder,
                builder.use("__group_bytes"),
                builder.if_else(
                    builder.equal(
                        builder.call_method(
                            builder.use("__group_character"), "wrap", builder.module_builder.types_int()
                        ),
                        builder.int_of(ord(".")),
                    ),
                    builder.call_method(builder.int_of(ord("/")), "wrap", byte_type),
                    builder.use("__group_character"),
                ),
            ),
        ),
        builder.let(
            "__group_path",
            builder.match_of(
                builder.call(builder.eval_builtin("str_from_utf8"), builder.use("__group_bytes")),
                "__group_string",
                None,
                entry("some", builder.use("__group_string")),
                entry(
                    "none",
                    builder.module_builder.panic(
                        builder.string("java maven: a group with its dots replaced is not UTF-8")
                    ),
                ),
            ),
        ),
        builder.let(
            bind,
            builder.concatenate(
                builder.string(MAVEN_REPOSITORY),
                builder.use("__group_path"),
                builder.string("/"),
                specification("artifact"),
                builder.string("/"),
                specification("version"),
                builder.string("/"),
                specification("artifact"),
                builder.string("-"),
                specification("version"),
                builder.string(".jar"),
            ),
        ),
    ]


def _hex_digest_statements(builder, hex_text, bind, fail):
    """Statements binding `bind` to the `list(byte)` the hex text `hex_` (a host string: 64 digits, either case)
    spells; another text leaves by `fail(message)`."""
    byte_type = builder.module_builder.types_byte()
    digit_number = builder.use("__digit_number")
    digit = builder.use("__digit")

    def between(low, high):
        return target_builder.and_bool(
            builder,
            builder.module_builder.operator_ge(digit_number, builder.int_of(ord(low))),
            builder.module_builder.operator_le(digit_number, builder.int_of(ord(high))),
        )

    return [
        builder.let("__hex_bytes", _string_bytes(builder, hex_text)),
        builder.if_only(
            builder.not_(builder.equal(builder.field(builder.use("__hex_bytes"), "len"), builder.int_of(64))),
            fail("java maven: sha256 must be 64 hex digits"),
        ),
        builder.let(bind, builder.list_new(byte_type)),
        builder.let("__high_digit", builder.int_of(-1)),
        builder.foreach(
            builder.use("__hex_bytes"),
            "__hex_character",
            builder.sequence(
                builder.let(
                    "__digit_number",
                    builder.call_method(builder.use("__hex_character"), "wrap", builder.module_builder.types_int()),
                ),
                builder.let(
                    "__digit",
                    builder.if_else(
                        between("0", "9"),
                        builder.module_builder.operator_sub(digit_number, builder.int_of(ord("0"))),
                        builder.if_else(
                            between("a", "f"),
                            builder.module_builder.operator_sub(digit_number, builder.int_of(ord("a") - 10)),
                            builder.if_else(
                                between("A", "F"),
                                builder.module_builder.operator_sub(digit_number, builder.int_of(ord("A") - 10)),
                                builder.int_of(-1),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.module_builder.operator_lt(digit, builder.int_of(0)),
                    fail("java maven: sha256 holds a non-hex character"),
                ),
                builder.if_else(
                    builder.module_builder.operator_lt(builder.use("__high_digit"), builder.int_of(0)),
                    builder.module_builder.set(builder.use("__high_digit"), digit),
                    builder.sequence(
                        target_builder.push(
                            builder,
                            builder.use(bind),
                            builder.call_method(
                                builder.module_builder.operator_add(
                                    builder.module_builder.operator_mul(
                                        builder.use("__high_digit"), builder.int_of(16)
                                    ),
                                    digit,
                                ),
                                "wrap",
                                byte_type,
                            ),
                        ),
                        builder.module_builder.set(builder.use("__high_digit"), builder.int_of(-1)),
                    ),
                ),
            ),
        ),
    ]


def maven_functions(builder, statements):
    """`java.maven_url{group, artifact, version}` (the repo1 URL of the coordinates' jar, a constant string) and
    `java.maven{group, artifact, version, sha256}` (the `source.remote.http` spec of that URL with the hex digest, for
    `open`)."""

    def specification_field(field_name):
        return builder.field(builder.use("definition"), field_name)

    coordinates = [("group", "string"), ("artifact", "string"), ("version", "string")]

    def define(kind, fields, *body_statements):
        target_builder.const_function(
            builder,
            statements,
            kind + "_definition",
            TARGET + "." + kind,
            body(
                builder,
                *target_builder.const_argument(
                    builder,
                    "java " + kind,
                    argument(builder, "argument"),
                    ("record", coordinates + fields),
                    "definition",
                ),
                *body_statements,
            ),
        )

    define(
        "maven_url",
        [],
        *_maven_url_statements(builder, specification_field, "__url"),
        return_method(
            builder,
            target_builder.ok_code_value(builder, staged_constant(builder, builder.lower(builder.use("__url")))),
        ),
    )
    define(
        "maven",
        [("sha256", "string")],
        *_maven_url_statements(builder, specification_field, "__url"),
        *_hex_digest_statements(
            builder,
            specification_field("sha256"),
            "__digest",
            lambda message: return_method(builder, error_code_value(builder, loc(builder), message)),
        ),
        return_method(
            builder,
            target_builder.ok_code_value(
                builder,
                staged_constant(
                    builder,
                    builder.call(
                        builder.module_builder.builtin("source", "remote", "http"),
                        builder.tuple(
                            builder.lower(builder.use("__url")),
                            builder.call(
                                builder.module_builder.builtin("source", "sha256"),
                                builder.lower(builder.use("__digest")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def jar_functions(builder, statements, shorthands):
    """`java.jar{bytes}`: the jar over the archive's bytes (its directory read; a malformed archive throws zip_reader's
    error) as the constant of its own type (`_self_value`; the call's block lowered, the constant is the block's
    value: an `eval.value` lifts as itself), whose fields are its class views (`jar_views`); and `maven_fns` (together
    JAR_KINDS)."""
    target_builder.set_function(
        builder,
        statements,
        TARGET,
        "jar",
        builder.record(entry("bytes", shorthands.bytes)),
        builder.module_builder.eval_value(),
        builder.sequence(
            builder.let(
                "__jar",
                construct(
                    builder,
                    "type_jar",
                    entry("id", target_builder.fresh_unique(builder)),
                    entry("bytes", argument(builder, "bytes")),
                    entry(
                        "entries",
                        builder.call(
                            builder.lower(builder.field(builder.use("zip_reader"), "entries")),
                            argument(builder, "bytes"),
                        ),
                    ),
                    entry("classes", builder.map_new(string_type(builder), eval_type(builder))),
                    entry("views", builder.map_new(string_type(builder), view_type(builder))),
                    entry("supers", builder.map_new(string_type(builder), string_type(builder))),
                    entry("parents", builder.map_new(string_type(builder), builder.list_type(string_type(builder)))),
                    entry("members", builder.map_new(string_type(builder), jar_members_type(builder))),
                    entry("pending", builder.list_new(string_type(builder))),
                    entry("unit", builder.option_none(lowered_object_type(builder, "java_unit"))),
                ),
            ),
            builder.return_(_self_value(builder, builder.use("__jar"))),
        ),
        exception_type=builder.field(builder.use("zip_reader"), "error", "type"),
    )
    maven_functions(builder, statements)
