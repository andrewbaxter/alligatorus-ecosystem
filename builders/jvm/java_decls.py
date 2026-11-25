"""java.atz, part three: the declared types. A function dependency (`func_declare`/`func_impl`) is a static method
(a `fn` unit); a static (`static_fn`, `static_field`) names a JDK member; a record (`record`, `record_declare` /
`record_impl`) is a final class with a named public field per key, a canonical constructor and `equals`/`hashCode`/
`toString` bootstrapped by `ObjectMethods`; an exception (`exception_declare`/`exception_impl`) the same extending
`java/lang/Exception`; a tagged union (`tagged_declare`/`tagged_impl`, options too) an abstract class with a final
subclass per variant holding `value`, its constructors `variant{ty, key}`; an interface (`object{name}` then
`members{object, methods, fields}`) a JVM interface, `method_ref{object, name}` its method called with the receiver
first, `o.m(args)` a bound method; an implementation (`impl{name, object, inner, methods}`) a final class implementing
the interface over an `inner` field, each method an instance method, made by `impl_new{ty}`; `host_class{name}` /
`host_interface{name}` a JDK type whose members `members` declares (`o.f` an instance field place), `host_new{cls,
params}` its constructor. Every declared class is a unit built when its members are given; a body using the type
records the unit among its needs."""

from .. import target_builder as tm
from ..source_builder import entry
from ..target_builder import (
    argument,
    aspect_call,
    lowered_object_type,
    accessor,
    and_bool,
    aspect_id,
    aspect_interface,
    body,
    cast_to_panic,
    cast_value,
    code_none,
    count_let,
    code_value_code,
    code_value_type,
    code_value_value_type,
    code_value_value,
    define_object,
    bool_false,
    error_code_value,
    has_aspect,
    inner_field,
    is_equal,
    loc,
    aspect_lookup,
    lower_use,
    construct,
    no_cast_to,
    ok_code_value,
    operator_id,
    or_bool,
    outer,
    reinterpret,
    return_method,
    self_type,
    source_type,
    string_type,
    object_type,
    eval_type,
    type_description,
    type_can_cast_from,
    xx,
)
from .asm_tables import ACCESS, HANDLE_KINDS
from .java_core import (
    DEP,
    ERROR,
    OBJECT,
    OBJECT_METHODS,
    OBJECT_METHODS_DESC,
    SORT_REF,
    append_code,
    class_of,
    code_of,
    ctor_desc,
    ctor_insns,
    cv_of_val,
    default_init,
    desc_of,
    empty_needs,
    ensure_local,
    fresh_local,
    hf,
    insts_new,
    is_throwable,
    load,
    mdesc_of,
    store_into,
    unit_of,
    use_unit_opt,
    vclass_rec,
    vconst,
    vmethod_rec,
    vv,
    vval,
    xmod,
)
from .java_types import _binop, _bool_of_jump, _java_type, bool_t, empty_callable, stand_in_dispatch, string_t

PUBLIC = ACCESS["public"]


def member_t(builder):
    return builder.record(
        entry("key", builder.module_builder.types_constkey()),
        entry("name", string_type(builder)),
        entry("ty", eval_type(builder)),
    )


def members_t(builder):
    return builder.list_type(member_t(builder))


def named_hint(builder, key, member_lists):
    """The tail of a "no member" error: when `key` is a string key, the qualified keys of the members of
    `member_lists` (lists of records with `name` and `key`) named by it ("; the members named X are keyed a, b"),
    empty when none."""
    return builder.module_builder.labeled(
        "__nh",
        builder.sequence(
            builder.match_of(
                builder.call(builder.eval_builtin("constkey_str"), key),
                "__nk",
                None,
                entry(
                    "some",
                    builder.sequence(
                        builder.let("__nks", builder.list_new(builder.module_builder.types_constkey())),
                        *[
                            builder.foreach(
                                members,
                                "__nm",
                                builder.if_only(
                                    builder.equal(builder.field(builder.use("__nm"), "name"), builder.use("__nk")),
                                    tm.push(builder, builder.use("__nks"), builder.field(builder.use("__nm"), "key")),
                                ),
                            )
                            for members in member_lists
                        ],
                        builder.if_only(
                            builder.module_builder.operator_gt(
                                builder.field(builder.use("__nks"), "len"), builder.int_of(0)
                            ),
                            builder.module_builder.return_to(
                                "__nh",
                                builder.concatenate(
                                    builder.string("; the members named "),
                                    builder.use("__nk"),
                                    builder.string(" are keyed "),
                                    tm.keys_joined(builder, builder.use("__nks"), ", "),
                                ),
                            ),
                        ),
                    ),
                ),
                entry("none", builder.sequence()),
            ),
            builder.module_builder.return_to(
                "__nh", builder.module_builder.as_(builder.string(""), string_type(builder))
            ),
        ),
    )


def variant_t(builder):
    return builder.record(entry("key", builder.module_builder.types_constkey()), entry("ty", eval_type(builder)))


def variants_t(builder):
    return builder.list_type(variant_t(builder))


def _use_unit(builder, mod, unit_opt, what):
    """The module records the declared type's unit (its class); a type without one yet (declared, not given its
    members) is the error."""
    return builder.match_of(
        unit_opt,
        "__u",
        None,
        entry("some", builder.sequence(builder.let("__uu", builder.call_method(mod, "use_unit", builder.use("__u"))))),
        entry(
            "none",
            return_method(
                builder,
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("java: "), what, builder.string(" is used before its members are given")
                    ),
                ),
            ),
        ),
    )


# --- function dependencies and statics ---


def fdep_fields(builder):
    return [
        ("id", tm.unique_type(builder)),
        ("name", string_type(builder)),
        ("params", builder.list_type(string_type(builder))),
        ("ty", eval_type(builder)),
        ("cell", object_type(builder, "vcell")),
    ]


def fdep_type(builder, x, j):
    """`vfdep{id, name, params, ty, cell}`: a function dependency (`tm.fdep_type`); its value is its class's symbol."""
    tm.fdep_type(
        builder,
        x,
        "vfdep",
        "java",
        "vfdep_m",
        "vcell",
        fdep_fields(builder),
        stand_in_dispatch(builder, "vfdep_m", inner_field(builder, "ty")),
        DEP,
        lambda ty_, sym: vval(builder, ty_, j.src("sym", name=sym)),
        "$",
    )


def static_type(builder, x, j):
    """`vstatic{owner, name, ty, is_field, is_iface}`: a JDK static method (its type `ty` a fn type) or static field (a
    place of type `ty`), standing in for `ty`; `is_iface`: the method is declared on an interface (its `invokestatic`
    and method handle refer to it through an `InterfaceMethodref`)."""
    fields = [
        ("owner", string_type(builder)),
        ("name", string_type(builder)),
        ("ty", eval_type(builder)),
        ("is_field", tm.bool_type(builder)),
        ("is_iface", tm.bool_type(builder)),
    ]
    unit = entry("unit", builder.call(builder.module_builder.types_option(), object_type(builder, "vunit")))
    define_object(builder, x, "vstatic", "java static", builder.record(*[entry(f, ft) for f, ft in fields], unit))
    x.append(
        builder.implement_interface(
            builder.use("vstatic"),
            object_type(builder, "vstatic_m"),
            *[entry(f, inner_field(builder, f)) for f, _ in fields],
        )
    )
    self_type(
        builder,
        x,
        "vstatic",
        builder.concatenate(
            builder.string("java static "),
            inner_field(builder, "owner"),
            builder.string("."),
            inner_field(builder, "name"),
        ),
        stand_in_dispatch(builder, "vstatic_m", inner_field(builder, "ty")),
        tm.can_cast_from_self(builder),
        tm.cast_from_self(builder),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                    type_can_cast_from(
                        builder, xx(builder), loc(builder), argument(builder, "dest_type"), inner_field(builder, "ty")
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            use_unit_opt(builder, xmod(builder), inner_field(builder, "unit")),
            builder.return_(
                cast_value(
                    builder,
                    xx(builder),
                    loc(builder),
                    argument(builder, "dest_type"),
                    builder.if_else(
                        inner_field(builder, "is_field"),
                        cv_of_val(
                            builder,
                            code_value_code(builder, argument(builder, "cv")),
                            inner_field(builder, "ty"),
                            j.src(
                                "sfield",
                                owner=inner_field(builder, "owner"),
                                name=inner_field(builder, "name"),
                                desc=desc_of(builder, xx(builder), inner_field(builder, "ty")),
                            ),
                            False,
                            True,
                        ),
                        cv_of_val(
                            builder,
                            code_value_code(builder, argument(builder, "cv")),
                            inner_field(builder, "ty"),
                            j.src(
                                "smethod",
                                owner=inner_field(builder, "owner"),
                                name=inner_field(builder, "name"),
                                itf=inner_field(builder, "is_iface"),
                            ),
                        ),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "vstatic_m"),
                    and_bool(
                        builder,
                        builder.equal(
                            inner_field(builder, "owner"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), "vstatic_m", "owner"),
                        ),
                        builder.equal(
                            inner_field(builder, "name"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), "vstatic_m", "name"),
                        ),
                    ),
                )
            ),
        ),
    )


# --- records ---


def record_type(builder, x, j):
    """`vt_rec{id, sym, named, impl, keys, elems, names, super_name, ctor, unit}`: a record class (an exception class when
    `super_name` is `java/lang/Exception`); a record with exactly its keys converts to it field by field (a new object
    through the canonical constructor), `r.k` reads the named field (a place), `==`/`!=` are `equals`."""
    keys = inner_field(builder, "keys")
    elems = inner_field(builder, "elems")
    names = inner_field(builder, "names")
    _java_type(
        builder,
        x,
        j,
        "vt_rec",
        builder.match_of(
            inner_field(builder, "named"),
            "__n",
            None,
            entry("some", builder.use("__n")),
            entry("none", builder.concatenate(builder.string("java.record "), inner_field(builder, "sym"))),
        ),
        "vrec_m",
        SORT_REF,
        builder.concatenate(builder.string("L"), inner_field(builder, "sym"), builder.string(";")),
        [
            aspect_id(builder, "field"),
            aspect_id(builder, "record"),
            operator_id(builder, "eq"),
            operator_id(builder, "ne"),
        ],
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                return_method(builder, builder.not_(bool_false(builder))),
            ),
            builder.let(
                "rk", aspect_lookup(builder, xx(builder), source_type(builder), aspect_interface(builder, "record"))
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("rk"), "is_some")), return_method(builder, bool_false(builder))
            ),
            count_let(builder, "rn"),
            builder.foreach(
                tm.interface_call_no_argument(
                    builder,
                    aspect_interface(builder, "record"),
                    "field_types",
                    builder.field(builder.use("rk"), "value"),
                ),
                "en",
                builder.sequence(
                    builder.increment(builder.field(builder.use("rn"), "v")),
                    builder.let("pt", tm.member_type(builder, keys, elems, builder.field(builder.use("en"), "key"))),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("pt"), "is_some")),
                        return_method(builder, bool_false(builder)),
                    ),
                    builder.if_only(
                        builder.not_(
                            type_can_cast_from(
                                builder,
                                xx(builder),
                                loc(builder),
                                builder.field(builder.use("pt"), "value"),
                                builder.field(builder.use("en"), "value"),
                            )
                        ),
                        return_method(builder, bool_false(builder)),
                    ),
                ),
            ),
            count_let(builder, "kn"),
            tm.count_loop(builder, "kn", keys),
            builder.return_(
                builder.equal(builder.field(builder.use("rn"), "v"), builder.field(builder.use("kn"), "v"))
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.let("mod", xmod(builder)),
            _use_unit(
                builder, builder.use("mod"), inner_field(builder, "unit"), type_description(builder, outer(builder))
            ),
            builder.let("rf", tm.composite_parts(builder, argument(builder, "cv"), "record")),
            builder.let("out", insts_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
            builder.let("fvs", builder.list_new(code_value_type(builder))),
            *tm.parts_each(
                builder,
                tm.fail_return(builder),
                "rcf",
                lambda part: tm.zip_lists(
                    builder,
                    keys,
                    elems,
                    "fk",
                    "fty",
                    eval_type(builder),
                    part.block(
                        builder.let(
                            "fv",
                            tm.unwrap_or(
                                builder,
                                cast_value(
                                    builder,
                                    xx(builder),
                                    loc(builder),
                                    builder.use("fty"),
                                    tm.unwrap_or(
                                        builder,
                                        builder.call_method(builder.use("rf"), "get", builder.use("fk")),
                                        part.fail,
                                    ),
                                ),
                                part.fail,
                            ),
                        ),
                        append_code(builder, builder.use("out"), code_value_code(builder, builder.use("fv"))),
                        tm.push(builder, builder.use("fvs"), builder.use("fv")),
                    ),
                ),
            ),
            builder.let("__rl", fresh_local(builder, builder.use("mod"), outer(builder))),
            tm.push(builder, builder.use("out"), j.type_op("new", inner_field(builder, "sym"))),
            tm.push(builder, builder.use("out"), j.op("dup")),
            builder.foreach(builder.use("fvs"), "fv", load(builder, builder.use("out"), builder.use("fv"))),
            tm.push(
                builder,
                builder.use("out"),
                j.invoke(
                    "invokespecial", inner_field(builder, "sym"), builder.string("<init>"), inner_field(builder, "ctor")
                ),
            ),
            tm.push(builder, builder.use("out"), j.local("astore", builder.use("__rl"))),
            builder.return_(
                ok_code_value(
                    builder,
                    cv_of_val(
                        builder,
                        code_of(builder, builder.use("out")),
                        outer(builder),
                        j.src("local", index=builder.use("__rl")),
                        True,
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "other"), "vrec_m")),
                return_method(builder, bool_false(builder)),
            ),
            builder.return_(
                builder.equal(
                    inner_field(builder, "id"),
                    aspect_call(builder, xx(builder), argument(builder, "other"), "vrec_m", "id"),
                )
            ),
        ),
        [
            ("keys", keys),
            ("elems", elems),
            ("id", inner_field(builder, "id")),
            ("sym", inner_field(builder, "sym")),
            ("super_name", inner_field(builder, "super_name")),
        ],
    )
    equals = lambda out: [  # noqa: E731
        tm.push(
            builder,
            out,
            j.invoke(
                "invokevirtual",
                inner_field(builder, "sym"),
                builder.string("equals"),
                builder.string("(Ljava/lang/Object;)Z"),
            ),
        )
    ]
    _binop(builder, x, j, "vt_rec", "eq", bool_t(builder), equals)
    _binop(builder, x, j, "vt_rec", "ne", bool_t(builder), lambda out: equals(out) + [push_ixor1(builder, j, out)])
    x.append(
        builder.implement_interface(
            builder.use("vt_rec"),
            aspect_interface(builder, "record"),
            entry(
                "field_types",
                builder.sequence(
                    builder.let("ft", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))),
                    tm.zip_lists(
                        builder,
                        keys,
                        elems,
                        "fk",
                        "fty",
                        eval_type(builder),
                        builder.call_method(
                            builder.use("ft"), "put", builder.tuple(builder.use("fk"), builder.use("fty"))
                        ),
                    ),
                    builder.return_(builder.use("ft")),
                ),
            ),
            entry(
                "take_fields",
                builder.sequence(
                    builder.let(
                        "fs",
                        builder.map_new(builder.module_builder.types_constkey(), tm.eresult_code_value_type(builder)),
                    ),
                    builder.let("rv", reinterpret(builder, argument(builder, "value"), "vval")),
                    builder.let(
                        "ol",
                        hf(builder, "h_local_index", builder.call_method(builder.use("rv"), "src", builder.tuple())),
                    ),
                    count_let(builder, "ri"),
                    tm.zip_lists(
                        builder,
                        keys,
                        elems,
                        "pk",
                        "pt",
                        eval_type(builder),
                        builder.sequence(
                            builder.call_method(
                                builder.use("fs"),
                                "put",
                                builder.tuple(
                                    builder.use("pk"),
                                    builder.eresult_ok(
                                        code_value_type(builder),
                                        cv_of_val(
                                            builder,
                                            code_none(builder, loc(builder)),
                                            builder.use("pt"),
                                            j.src(
                                                "field",
                                                obj=builder.use("ol"),
                                                owner=inner_field(builder, "sym"),
                                                name=builder.call_method(
                                                    names, "get", builder.field(builder.use("ri"), "v")
                                                ),
                                                desc=desc_of(builder, xx(builder), builder.use("pt")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            builder.increment(builder.field(builder.use("ri"), "v")),
                        ),
                    ),
                    builder.return_(builder.use("fs")),
                ),
            ),
        )
    )
    x.append(
        builder.method_implementation(
            builder.use("vt_rec"),
            "set_fields",
            builder.record(
                entry("keys", builder.list_type(builder.module_builder.types_constkey())),
                entry("elems", builder.list_type(eval_type(builder))),
                entry("names", builder.list_type(string_type(builder))),
                entry("ctor", string_type(builder)),
                entry("unit", object_type(builder, "vunit")),
            ),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    builder.if_only(
                        inner_field(builder, "impl"),
                        builder.module_builder.panic(
                            builder.concatenate(
                                builder.string("java: record "),
                                inner_field(builder, "sym"),
                                builder.string(" is implemented twice"),
                            )
                        ),
                    ),
                    builder.module_builder.set(inner_field(builder, "keys"), argument(builder, "keys")),
                    builder.module_builder.set(inner_field(builder, "elems"), argument(builder, "elems")),
                    builder.module_builder.set(inner_field(builder, "names"), argument(builder, "names")),
                    builder.module_builder.set(inner_field(builder, "ctor"), argument(builder, "ctor")),
                    builder.module_builder.set(
                        inner_field(builder, "unit"),
                        builder.option_some(lowered_object_type(builder, "vunit"), argument(builder, "unit")),
                    ),
                    builder.module_builder.set(
                        inner_field(builder, "impl"),
                        builder.module_builder.as_(builder.boolean(True), tm.bool_type(builder)),
                    ),
                )
            ),
        )
    )
    accessor(builder, x, "vt_rec", "sym", string_type(builder))
    accessor(
        builder, x, "vt_rec", "unit", builder.call(builder.module_builder.types_option(), object_type(builder, "vunit"))
    )
    # `r.k`: the named field, a place over the record's local
    x.append(
        builder.implement_interface(
            builder.use("vt_rec"),
            aspect_interface(builder, "field"),
            entry(
                "field",
                body(
                    builder,
                    builder.let(
                        "v",
                        tm.unwrap_code_value_method(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "value")),
                        ),
                    ),
                    builder.let("key", argument(builder, "key")),
                    builder.let("ix", tm.member_index(builder, keys, builder.use("key"))),
                    builder.let("pt", tm.member_type(builder, keys, elems, builder.use("key"))),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("pt"), "is_some")),
                        return_method(
                            builder,
                            error_code_value(
                                builder,
                                loc(builder),
                                builder.concatenate(
                                    builder.string("java: the record has no field "),
                                    tm.key_string(builder, builder.use("key")),
                                ),
                            ),
                        ),
                    ),
                    builder.let("mod", xmod(builder)),
                    _use_unit(
                        builder,
                        builder.use("mod"),
                        inner_field(builder, "unit"),
                        type_description(builder, outer(builder)),
                    ),
                    builder.let("out", insts_new(builder)),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                    *ensure_local(builder, j, builder.use("out"), builder.use("mod"), builder.use("v"), outer(builder)),
                    builder.return_(
                        ok_code_value(
                            builder,
                            cv_of_val(
                                builder,
                                code_of(builder, builder.use("out")),
                                builder.field(builder.use("pt"), "value"),
                                j.src(
                                    "field",
                                    obj=builder.use("__ol"),
                                    owner=inner_field(builder, "sym"),
                                    name=builder.call_method(names, "get", builder.use("ix")),
                                    desc=desc_of(builder, xx(builder), builder.field(builder.use("pt"), "value")),
                                ),
                                False,
                                True,
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def push_ixor1(builder, j, out):
    """The instruction negating the bool (an int 0/1) on the stack, pushed to `out`: `iconst_1; ixor` as two pushes
    would be; one statement."""
    return builder.sequence(tm.push(builder, out, j.op("iconst_1")), tm.push(builder, out, j.op("ixor")))


def record_unit(builder, j, sym, super_name, names, elems, descs):
    """The class unit of a record `sym` extending `super_name`: a public field per member (`names`, the descriptors
    `descs`), the canonical constructor `<init>(descs)V`, and `equals`/`hashCode`/`toString` bootstrapped by
    `java/lang/runtime/ObjectMethods` over the fields' getter handles."""
    self_desc = builder.concatenate(builder.string("L"), sym, builder.string(";"))
    bsm = vconst(
        j,
        "handle",
        kind=j.n(HANDLE_KINDS["invoke_static"]),
        owner=builder.string(OBJECT_METHODS),
        name=builder.string("bootstrap"),
        desc=builder.string(OBJECT_METHODS_DESC),
        itf=j.L.false(),
    )

    def indy_method(name, args_desc, ret_desc, loads, ret_op):
        return vmethod_rec(
            builder,
            builder.string(name),
            builder.string("(" + args_desc + ")" + ret_desc),
            builder.int_of(PUBLIC),
            builder.list_new(
                builder.lower(builder.use("vinsn_t")),
                *[j.local("aload", j.n(i)) for i in range(loads)],
                j.insn(
                    "indy",
                    name=builder.string(name),
                    desc=builder.concatenate(
                        builder.string("("), self_desc, builder.string(args_desc + ")" + ret_desc)
                    ),
                    handle=bsm,
                    args=builder.use("__bargs"),
                ),
                j.op(ret_op),
            ),
        )

    return unit_of(
        builder,
        j,
        sym,
        "cls",
        builder.module_builder.labeled(
            "__ru",
            builder.sequence(
                builder.let("__fs", builder.list_new(builder.lower(builder.use("vfield_r_t")))),
                builder.let(
                    "__bnames",
                    builder.record(entry("v", builder.module_builder.as_(builder.string(""), string_type(builder)))),
                ),
                builder.let("__getters", builder.list_new(builder.lower(builder.use("vconst_t")))),
                count_let(builder, "__fi"),
                tm.zip_lists(
                    builder,
                    names,
                    descs,
                    "__n",
                    "__d",
                    string_type(builder),
                    builder.sequence(
                        tm.push(
                            builder,
                            builder.use("__fs"),
                            builder.module_builder.as_(
                                builder.record(
                                    entry("name", builder.use("__n")),
                                    entry("desc", builder.use("__d")),
                                    entry("flags", builder.int_of(PUBLIC)),
                                ),
                                builder.lower(builder.use("vfield_r_t")),
                            ),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("__bnames"), "v"),
                            builder.concatenate(
                                builder.field(builder.use("__bnames"), "v"),
                                builder.if_else(
                                    builder.equal(builder.field(builder.use("__fi"), "v"), builder.int_of(0)),
                                    builder.module_builder.as_(builder.string(""), string_type(builder)),
                                    builder.module_builder.as_(builder.string(";"), string_type(builder)),
                                ),
                                builder.use("__n"),
                            ),
                        ),
                        tm.push(
                            builder,
                            builder.use("__getters"),
                            vconst(
                                j,
                                "handle",
                                kind=j.n(HANDLE_KINDS["get_field"]),
                                owner=sym,
                                name=builder.use("__n"),
                                desc=builder.use("__d"),
                                itf=j.L.false(),
                            ),
                        ),
                        builder.increment(builder.field(builder.use("__fi"), "v")),
                    ),
                ),
                builder.let(
                    "__bargs",
                    builder.list_new(
                        builder.lower(builder.use("vconst_t")),
                        vconst(j, "cls", name=sym),
                        vconst(j, "str", v=builder.field(builder.use("__bnames"), "v")),
                    ),
                ),
                builder.foreach(
                    builder.use("__getters"), "__g", tm.push(builder, builder.use("__bargs"), builder.use("__g"))
                ),
                builder.module_builder.return_to(
                    "__ru",
                    vclass_rec(
                        builder,
                        sym,
                        builder.string(super_name) if isinstance(super_name, str) else super_name,
                        builder.list_new(string_type(builder)),
                        builder.int_of(PUBLIC | ACCESS["final"] | ACCESS["super"]),
                        builder.use("__fs"),
                        builder.list_new(
                            builder.lower(builder.use("vmethod_r_t")),
                            vmethod_rec(
                                builder,
                                builder.string("<init>"),
                                ctor_desc(builder, descs),
                                builder.int_of(PUBLIC),
                                ctor_insns(
                                    builder,
                                    j,
                                    xx(builder),
                                    sym,
                                    builder.string(super_name) if isinstance(super_name, str) else super_name,
                                    names,
                                    elems,
                                ),
                            ),
                            indy_method("equals", "Ljava/lang/Object;", "Z", 2, "ireturn"),
                            indy_method("hashCode", "", "I", 1, "ireturn"),
                            indy_method("toString", "", "Ljava/lang/String;", 1, "areturn"),
                        ),
                    ),
                ),
            ),
        ),
        empty_needs(builder),
        loc(builder),
    )


# --- tagged unions ---


def variant_cls(builder, sym, key):
    """The class name of the variant `key` of the union class `sym`: `sym$<field name of key>`."""
    return builder.concatenate(sym, builder.string("$"), hf(builder, "h_field_name", key))


def is_unit(builder, typ):
    return has_aspect(builder, xx(builder), typ, "vunitt_m")


def tagged_type(builder, x, j):
    """`vt_tagged{id, sym, named, impl, variants, unit, vunits}`: a tagged union: an abstract class whose permitted
    subclasses are one final class per variant holding the payload in `value`; made by its variant constructors,
    converting only from itself; `match` tests with `instanceof` and extracts with `checkcast; getfield value`."""
    variants = inner_field(builder, "variants")
    _java_type(
        builder,
        x,
        j,
        "vt_tagged",
        builder.match_of(
            inner_field(builder, "named"),
            "__n",
            None,
            entry("some", builder.use("__n")),
            entry("none", builder.concatenate(builder.string("java.tagged "), inner_field(builder, "sym"))),
        ),
        "vtagged_m",
        SORT_REF,
        builder.concatenate(builder.string("L"), inner_field(builder, "sym"), builder.string(";")),
        [builder.eval_builtin("aspect_union_id")],
        tm.can_cast_from_self(builder),
        tm.cast_from_self(builder),
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "other"), "vtagged_m")),
                return_method(builder, bool_false(builder)),
            ),
            builder.return_(
                builder.equal(
                    inner_field(builder, "id"),
                    aspect_call(builder, xx(builder), argument(builder, "other"), "vtagged_m", "id"),
                )
            ),
        ),
        [("variants", variants), ("id", inner_field(builder, "id")), ("sym", inner_field(builder, "sym"))],
    )
    accessor(builder, x, "vt_tagged", "variants", variants_t(builder))
    accessor(builder, x, "vt_tagged", "sym", string_type(builder))
    accessor(
        builder,
        x,
        "vt_tagged",
        "unit",
        builder.call(builder.module_builder.types_option(), object_type(builder, "vunit")),
    )
    accessor(builder, x, "vt_tagged", "vunits", builder.list_type(object_type(builder, "vunit")))
    x.append(
        builder.method_implementation(
            builder.use("vt_tagged"),
            "set_variants",
            builder.record(
                entry("variants", variants_t(builder)),
                entry("unit", object_type(builder, "vunit")),
                entry("vunits", builder.list_type(object_type(builder, "vunit"))),
            ),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    builder.if_only(
                        inner_field(builder, "impl"),
                        builder.module_builder.panic(
                            builder.concatenate(
                                builder.string("java: tagged union "),
                                inner_field(builder, "sym"),
                                builder.string(" is implemented twice"),
                            )
                        ),
                    ),
                    builder.module_builder.set(inner_field(builder, "variants"), argument(builder, "variants")),
                    builder.module_builder.set(
                        inner_field(builder, "unit"),
                        builder.option_some(lowered_object_type(builder, "vunit"), argument(builder, "unit")),
                    ),
                    builder.module_builder.set(inner_field(builder, "vunits"), argument(builder, "vunits")),
                    builder.module_builder.set(
                        inner_field(builder, "impl"),
                        builder.module_builder.as_(builder.boolean(True), tm.bool_type(builder)),
                    ),
                )
            ),
        )
    )
    picked = [
        builder.let(
            "b",
            tm.unwrap_code_value_method(
                builder, cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "base"))
            ),
        ),
        builder.let("vr", builder.call_method(variants, "get", argument(builder, "variant_index"))),
        builder.let("vcls", variant_cls(builder, inner_field(builder, "sym"), builder.field(builder.use("vr"), "key"))),
        builder.let("mod", xmod(builder)),
        *use_units(
            builder,
            builder.use("mod"),
            inner_field(builder, "unit"),
            inner_field(builder, "vunits"),
            type_description(builder, outer(builder)),
        ),
        builder.let("out", insts_new(builder)),
        append_code(builder, builder.use("out"), code_value_code(builder, builder.use("b"))),
        *ensure_local(builder, j, builder.use("out"), builder.use("mod"), builder.use("b"), outer(builder)),
    ]
    x.append(
        builder.implement_interface(
            builder.use("vt_tagged"),
            builder.eval_builtin("aspect_union"),
            entry(
                "variants",
                builder.sequence(
                    builder.let(
                        "__vs", builder.list_new(builder.module_builder.builtin("types", "aspect_union_variant"))
                    ),
                    builder.foreach(
                        variants,
                        "__v",
                        tm.push(
                            builder,
                            builder.use("__vs"),
                            builder.call(
                                builder.eval_builtin("aspect_union_variant"),
                                builder.record(
                                    entry("key", builder.field(builder.use("__v"), "key")),
                                    entry("type", builder.field(builder.use("__v"), "ty")),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(builder.use("__vs")),
                ),
            ),
            entry(
                "test",
                body(
                    builder,
                    *picked,
                    builder.let("bt", bool_t(builder)),
                    builder.let("__rl", fresh_local(builder, builder.use("mod"), builder.use("bt"))),
                    tm.push(builder, builder.use("out"), j.local("aload", builder.use("__ol"))),
                    tm.push(builder, builder.use("out"), j.type_op("instanceof", builder.use("vcls"))),
                    store_into(builder, builder.use("out"), builder.use("__rl"), builder.use("bt")),
                    builder.return_(
                        ok_code_value(
                            builder,
                            cv_of_val(
                                builder,
                                code_of(builder, builder.use("out")),
                                builder.use("bt"),
                                j.src("local", index=builder.use("__rl")),
                                True,
                            ),
                        )
                    ),
                ),
            ),
            entry(
                "extract",
                body(
                    builder,
                    *picked,
                    builder.let("pt", builder.field(builder.use("vr"), "ty")),
                    builder.if_only(
                        is_unit(builder, builder.use("pt")),
                        return_method(
                            builder,
                            ok_code_value(
                                builder,
                                cv_of_val(
                                    builder,
                                    code_of(builder, builder.use("out")),
                                    builder.use("pt"),
                                    j.src("cint", v=builder.int_of(0)),
                                ),
                            ),
                        ),
                    ),
                    builder.let("__rl", fresh_local(builder, builder.use("mod"), outer(builder))),
                    tm.push(builder, builder.use("out"), j.local("aload", builder.use("__ol"))),
                    tm.push(builder, builder.use("out"), j.type_op("checkcast", builder.use("vcls"))),
                    tm.push(builder, builder.use("out"), j.local("astore", builder.use("__rl"))),
                    builder.return_(
                        ok_code_value(
                            builder,
                            cv_of_val(
                                builder,
                                code_of(builder, builder.use("out")),
                                builder.use("pt"),
                                j.src(
                                    "field",
                                    obj=builder.use("__rl"),
                                    owner=builder.use("vcls"),
                                    name=builder.string("value"),
                                    desc=desc_of(builder, xx(builder), builder.use("pt")),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def use_units(builder, mod, unit_opt, vunits, what):
    """Statements recording a union's units on the module: the base class (`_use_unit`: given, or the error) and every
    variant class."""
    return [
        _use_unit(builder, mod, unit_opt, what),
        builder.foreach(
            vunits,
            "__vu",
            builder.sequence(builder.let("__vuu", builder.call_method(mod, "use_unit", builder.use("__vu")))),
        ),
    ]


def tagged_unit(builder, j, sym, keys):
    """The base class unit of a tagged union `sym`: public abstract, its permitted subclasses the variant classes."""
    return unit_of(
        builder,
        j,
        sym,
        "cls",
        builder.module_builder.labeled(
            "__tu",
            builder.sequence(
                builder.let("__pm", builder.list_new(string_type(builder))),
                builder.foreach(
                    keys, "__k", tm.push(builder, builder.use("__pm"), variant_cls(builder, sym, builder.use("__k")))
                ),
                builder.module_builder.return_to(
                    "__tu",
                    vclass_rec(
                        builder,
                        sym,
                        builder.string(OBJECT),
                        builder.list_new(string_type(builder)),
                        builder.int_of(PUBLIC | ACCESS["abstract"] | ACCESS["super"]),
                        builder.list_new(builder.lower(builder.use("vfield_r_t"))),
                        builder.list_new(
                            builder.lower(builder.use("vmethod_r_t")),
                            vmethod_rec(
                                builder,
                                builder.string("<init>"),
                                builder.string("()V"),
                                builder.int_of(PUBLIC),
                                default_init(builder, j, builder.string(OBJECT)),
                            ),
                        ),
                        builder.use("__pm"),
                    ),
                ),
            ),
        ),
        empty_needs(builder),
        loc(builder),
    )


def variant_units(builder, j, sym, keys, elems):
    """The variant class units of the tagged union `sym`: `public final class sym$<variant> extends sym`, a
    `public final value` field of the payload type (none for `unit`) and the constructor `(payload)V` or `()V`."""
    return builder.module_builder.labeled(
        "__vus",
        builder.sequence(
            builder.let("__vus", builder.list_new(lowered_object_type(builder, "vunit"))),
            tm.zip_lists(
                builder,
                keys,
                elems,
                "__k",
                "__t",
                eval_type(builder),
                builder.sequence(
                    builder.let("__vc", variant_cls(builder, sym, builder.use("__k"))),
                    builder.let("__pn", builder.list_new(string_type(builder))),
                    builder.let("__pt", builder.list_new(eval_type(builder))),
                    builder.let("__pd", builder.list_new(string_type(builder))),
                    builder.let("__pf", builder.list_new(builder.lower(builder.use("vfield_r_t")))),
                    builder.if_only(
                        builder.not_(is_unit(builder, builder.use("__t"))),
                        builder.sequence(
                            tm.push(builder, builder.use("__pn"), builder.string("value")),
                            tm.push(builder, builder.use("__pt"), builder.use("__t")),
                            tm.push(builder, builder.use("__pd"), desc_of(builder, xx(builder), builder.use("__t"))),
                            tm.push(
                                builder,
                                builder.use("__pf"),
                                builder.module_builder.as_(
                                    builder.record(
                                        entry("name", builder.string("value")),
                                        entry("desc", desc_of(builder, xx(builder), builder.use("__t"))),
                                        entry("flags", builder.int_of(PUBLIC | ACCESS["final"])),
                                    ),
                                    builder.lower(builder.use("vfield_r_t")),
                                ),
                            ),
                        ),
                    ),
                    tm.push(
                        builder,
                        builder.use("__vus"),
                        unit_of(
                            builder,
                            j,
                            builder.use("__vc"),
                            "cls",
                            vclass_rec(
                                builder,
                                builder.use("__vc"),
                                sym,
                                builder.list_new(string_type(builder)),
                                builder.int_of(PUBLIC | ACCESS["final"] | ACCESS["super"]),
                                builder.use("__pf"),
                                builder.list_new(
                                    builder.lower(builder.use("vmethod_r_t")),
                                    vmethod_rec(
                                        builder,
                                        builder.string("<init>"),
                                        ctor_desc(builder, builder.use("__pd")),
                                        builder.int_of(PUBLIC),
                                        ctor_insns(
                                            builder,
                                            j,
                                            xx(builder),
                                            builder.use("__vc"),
                                            sym,
                                            builder.use("__pn"),
                                            builder.use("__pt"),
                                        ),
                                    ),
                                ),
                            ),
                            empty_needs(builder),
                            loc(builder),
                        ),
                    ),
                ),
            ),
            builder.module_builder.return_to("__vus", builder.use("__vus")),
        ),
    )


def variant_type(builder, x, j):
    """`vt_variant{ty, key, index, payload}`: the constructor of a variant: a new object of the variant's class over
    the converted argument (none for a `unit` payload)."""
    marker = "vvariant_m"
    empty_callable(
        builder,
        x,
        "vt_variant",
        marker,
        builder.concatenate(
            builder.string("java variant "),
            tm.key_string(builder, inner_field(builder, "key")),
            builder.string(" of "),
            type_description(builder, inner_field(builder, "ty")),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), marker),
                    and_bool(
                        builder,
                        builder.equal(
                            inner_field(builder, "key"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), marker, "key"),
                        ),
                        is_equal(
                            builder,
                            xx(builder),
                            inner_field(builder, "ty"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), marker, "ty"),
                        ),
                    ),
                )
            ),
        ),
        [("ty", inner_field(builder, "ty")), ("key", inner_field(builder, "key"))],
        body(
            builder,
            builder.let(
                "v",
                tm.unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder,
                        xx(builder),
                        loc(builder),
                        inner_field(builder, "payload"),
                        argument(builder, "argument"),
                    ),
                ),
            ),
            builder.let("mod", xmod(builder)),
            builder.let("tt", reinterpret(builder, inner_field(builder, "ty"), "vt_tagged")),
            builder.let("sym", builder.call_method(builder.use("tt"), "sym", builder.tuple())),
            builder.let("vcls", variant_cls(builder, builder.use("sym"), inner_field(builder, "key"))),
            *use_units(
                builder,
                builder.use("mod"),
                builder.call_method(builder.use("tt"), "unit", builder.tuple()),
                builder.call_method(builder.use("tt"), "vunits", builder.tuple()),
                type_description(builder, inner_field(builder, "ty")),
            ),
            builder.let("out", insts_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
            builder.let("__rl", fresh_local(builder, builder.use("mod"), inner_field(builder, "ty"))),
            tm.push(builder, builder.use("out"), j.type_op("new", builder.use("vcls"))),
            tm.push(builder, builder.use("out"), j.op("dup")),
            builder.if_else(
                is_unit(builder, inner_field(builder, "payload")),
                tm.push(
                    builder,
                    builder.use("out"),
                    j.invoke("invokespecial", builder.use("vcls"), builder.string("<init>"), builder.string("()V")),
                ),
                builder.sequence(
                    load(builder, builder.use("out"), builder.use("v")),
                    tm.push(
                        builder,
                        builder.use("out"),
                        j.invoke(
                            "invokespecial",
                            builder.use("vcls"),
                            builder.string("<init>"),
                            builder.concatenate(
                                builder.string("("),
                                desc_of(builder, xx(builder), inner_field(builder, "payload")),
                                builder.string(")V"),
                            ),
                        ),
                    ),
                ),
            ),
            tm.push(builder, builder.use("out"), j.local("astore", builder.use("__rl"))),
            builder.return_(
                ok_code_value(
                    builder,
                    cv_of_val(
                        builder,
                        code_of(builder, builder.use("out")),
                        inner_field(builder, "ty"),
                        j.src("local", index=builder.use("__rl")),
                        True,
                    ),
                )
            ),
        ),
    )


def _member_key(builder, m):
    return builder.field(m, "key")


def _member_in(builder, members, key):
    return builder.field(
        tm.member_find(builder, members, member_t(builder), lambda m: _member_key(builder, m), key), "value"
    )


def declared_object_type(builder, x, j):
    """`vt_obj{id, name, host, itf, methods, fields, unit}`: a declared interface (`object{name}`, its unit built by
    `members`), a JDK class (`host_class{name}`) or a JDK interface (`host_interface{name}`); `o.m` yields the bound
    method, `o.f` a declared instance field (a place); an implementation converts to it."""
    methods = inner_field(builder, "methods")
    fields = inner_field(builder, "fields")
    _java_type(
        builder,
        x,
        j,
        "vt_obj",
        inner_field(builder, "name"),
        "vobj_m",
        SORT_REF,
        builder.concatenate(builder.string("L"), inner_field(builder, "name"), builder.string(";")),
        [aspect_id(builder, "field"), operator_id(builder, "eq"), operator_id(builder, "ne")],
        tm.can_cast_from_self(builder),
        tm.cast_from_self(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "vobj_m"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "vobj_m", "id"),
                        inner_field(builder, "id"),
                    ),
                )
            ),
        ),
        [
            ("id", inner_field(builder, "id")),
            ("name", inner_field(builder, "name")),
            ("host", inner_field(builder, "host")),
            ("itf", inner_field(builder, "itf")),
        ],
    )
    for o, jump in [("eq", "if_acmpeq"), ("ne", "if_acmpne")]:
        _binop(builder, x, j, "vt_obj", o, bool_t(builder), lambda out, jump=jump: _bool_of_jump(builder, j, out, jump))
    accessor(builder, x, "vt_obj", "id", tm.unique_type(builder))
    accessor(builder, x, "vt_obj", "name", string_type(builder))
    accessor(builder, x, "vt_obj", "host", tm.bool_type(builder))
    accessor(builder, x, "vt_obj", "itf", tm.bool_type(builder))
    accessor(builder, x, "vt_obj", "methods", members_t(builder))
    accessor(
        builder, x, "vt_obj", "unit", builder.call(builder.module_builder.types_option(), object_type(builder, "vunit"))
    )
    x.append(
        builder.method_implementation(
            builder.use("vt_obj"),
            "set_members",
            builder.record(
                entry("methods", members_t(builder)),
                entry("fields", members_t(builder)),
                entry("unit", builder.call(builder.module_builder.types_option(), object_type(builder, "vunit"))),
            ),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    builder.module_builder.set(inner_field(builder, "methods"), argument(builder, "methods")),
                    builder.module_builder.set(inner_field(builder, "fields"), argument(builder, "fields")),
                    builder.module_builder.set(inner_field(builder, "unit"), argument(builder, "unit")),
                )
            ),
        )
    )
    # `o.m`: the method bound to its receiver; `o.f`: the instance field, a place over the object's local
    x.append(
        builder.implement_interface(
            builder.use("vt_obj"),
            aspect_interface(builder, "field"),
            entry(
                "field",
                body(
                    builder,
                    builder.let(
                        "v",
                        tm.unwrap_code_value_method(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "value")),
                        ),
                    ),
                    builder.foreach(
                        methods,
                        "mm",
                        builder.if_only(
                            builder.equal(_member_key(builder, builder.use("mm")), argument(builder, "key")),
                            return_method(
                                builder,
                                ok_code_value(
                                    builder,
                                    tm.code_value_of(
                                        builder,
                                        code_value_code(builder, builder.use("v")),
                                        builder.call(
                                            builder.eval_builtin("value_empty"),
                                            construct(
                                                builder,
                                                "vt_method",
                                                entry("owner", inner_field(builder, "name")),
                                                entry("name", builder.field(builder.use("mm"), "name")),
                                                entry("sig", builder.field(builder.use("mm"), "ty")),
                                                entry("itf", inner_field(builder, "itf")),
                                                entry("unit", inner_field(builder, "unit")),
                                                entry(
                                                    "recv",
                                                    tm.code_value_of(
                                                        builder,
                                                        code_none(builder, loc(builder)),
                                                        code_value_value(builder, builder.use("v")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.foreach(
                        fields,
                        "ff",
                        builder.if_only(
                            builder.equal(_member_key(builder, builder.use("ff")), argument(builder, "key")),
                            builder.sequence(
                                builder.let("mod", xmod(builder)),
                                use_unit_opt(builder, builder.use("mod"), inner_field(builder, "unit")),
                                builder.let("out", insts_new(builder)),
                                append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                                *ensure_local(
                                    builder, j, builder.use("out"), builder.use("mod"), builder.use("v"), outer(builder)
                                ),
                                return_method(
                                    builder,
                                    ok_code_value(
                                        builder,
                                        cv_of_val(
                                            builder,
                                            code_of(builder, builder.use("out")),
                                            builder.field(builder.use("ff"), "ty"),
                                            j.src(
                                                "field",
                                                obj=builder.use("__ol"),
                                                owner=inner_field(builder, "name"),
                                                name=builder.field(builder.use("ff"), "name"),
                                                desc=desc_of(
                                                    builder, xx(builder), builder.field(builder.use("ff"), "ty")
                                                ),
                                            ),
                                            False,
                                            True,
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("java: "),
                                inner_field(builder, "name"),
                                builder.string(" has no member "),
                                tm.key_string(builder, argument(builder, "key")),
                                named_hint(builder, argument(builder, "key"), [methods, fields]),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _method_call(builder, x, j, obj, params, ret, owner, name, itf, unit_opt, receiver_params):
    """The `function` aspect of a bound method or a method reference: the receiver (bound, or the first argument)
    then the arguments loaded, `invokeinterface`/`invokevirtual`, the result in a fresh local."""

    def call_insns():
        return builder.sequence(
            builder.foreach(builder.use("args"), "__ac", load(builder, builder.use("out"), builder.use("__ac"))),
            tm.push(
                builder,
                builder.use("out"),
                j.insn(
                    "invoke",
                    opcode=builder.if_else(itf, j.n(185), j.n(182)),
                    owner=owner,
                    name=name,
                    desc=mdesc_of(builder, xx(builder), builder.use("__sig")),
                    itf=itf,
                ),
            ),
        )

    tm.function_call_implementation(
        builder,
        x,
        obj,
        params,
        ret,
        [
            builder.let("__sig", inner_field(builder, "sig")),
            builder.let("mod", xmod(builder)),
            use_unit_opt(builder, builder.use("mod"), unit_opt),
        ]
        + (
            [
                builder.let("__ps", builder.list_new(eval_type(builder), inner_field(builder, "object"))),
                builder.foreach(
                    aspect_call(builder, xx(builder), inner_field(builder, "sig"), "vfn_m", "parameters"),
                    "__p",
                    tm.push(builder, builder.use("__ps"), builder.use("__p")),
                ),
            ]
            if receiver_params
            else [append_code(builder, builder.use("out"), code_value_code(builder, tm.receiver_of(builder)))]
        ),
        False,
        instructions_new=lambda: insts_new(builder),
        append_code=lambda out, code: append_code(builder, out, code),
        code_of=lambda insts: code_of(builder, insts),
        current_module=lambda: xmod(builder),
        operand_value_type=code_value_type(builder),
        operand_value_of=lambda cv: cv,
        operand=lambda xx_, loc_, mod_, ty_, cv: tm.must_ok(builder, cast_value(builder, xx_, loc_, ty_, cv)),
        variadic=None,
        is_void=lambda ty_: has_aspect(builder, xx(builder), ty_, "vvoid_m"),
        call_void=lambda: ([] if receiver_params else [load(builder, builder.use("out"), tm.receiver_of(builder))])
        + [call_insns()],
        call_valued=lambda: (
            ([] if receiver_params else [load(builder, builder.use("out"), tm.receiver_of(builder))])
            + [
                builder.let("__rl", fresh_local(builder, xmod(builder), ret)),
                call_insns(),
                store_into(builder, builder.use("out"), builder.use("__rl"), ret),
            ],
            vval(builder, ret, j.src("local", index=builder.use("__rl")), True),
        ),
        exception_type=aspect_call(builder, xx(builder), inner_field(builder, "sig"), "vfn_m", "throws"),
        receiver=receiver_params,
    )


def method_type(builder, x, j):
    """`vt_method{owner, name, sig, itf, unit, recv}`: a method bound to its receiver."""
    tm.method_type(
        builder,
        x,
        "vt_method",
        "java method",
        fields=(
            entry("owner", string_type(builder)),
            entry("name", string_type(builder)),
            entry("sig", eval_type(builder)),
            entry("itf", tm.bool_type(builder)),
            entry("unit", builder.call(builder.module_builder.types_option(), object_type(builder, "vunit"))),
        ),
        description_expression=builder.concatenate(
            builder.string("java method "),
            inner_field(builder, "owner"),
            builder.string("."),
            inner_field(builder, "name"),
        ),
    )
    _method_call(
        builder,
        x,
        j,
        "vt_method",
        aspect_call(builder, xx(builder), inner_field(builder, "sig"), "vfn_m", "parameters"),
        aspect_call(builder, xx(builder), inner_field(builder, "sig"), "vfn_m", "ret"),
        inner_field(builder, "owner"),
        inner_field(builder, "name"),
        inner_field(builder, "itf"),
        inner_field(builder, "unit"),
        False,
    )


def mref_type(builder, x, j):
    """`vt_mref{object, name, sig}`: `S.m((x, a, ...))` is `x.m(a, ...)`: the receiver converts to the object type."""
    marker = "vmref_m"
    self_type(
        builder,
        x,
        "vt_mref",
        builder.concatenate(
            builder.string("java method reference "),
            type_description(builder, inner_field(builder, "object")),
            builder.string("."),
            inner_field(builder, "name"),
        ),
        builder.aspect_dispatch(
            lower_use(builder, marker + "_id"), aspect_id(builder, "function"), aspect_id(builder, "bind")
        ),
        tm.no_cast_from(builder),
        tm.cast_from_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), marker),
                    and_bool(
                        builder,
                        builder.equal(
                            inner_field(builder, "name"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), marker, "name"),
                        ),
                        is_equal(
                            builder,
                            xx(builder),
                            inner_field(builder, "object"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), marker, "object"),
                        ),
                    ),
                )
            ),
        ),
    )
    x.append(
        builder.implement_interface(
            builder.use("vt_mref"),
            object_type(builder, marker),
            entry("object", inner_field(builder, "object")),
            entry("name", inner_field(builder, "name")),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("vt_mref"),
            builder.module_builder.eval_aspect_bind(),
            entry("bind", tm.bind_empty(builder, "vebinding")),
        )
    )
    oo = reinterpret(builder, inner_field(builder, "object"), "vt_obj")
    _method_call(
        builder,
        x,
        j,
        "vt_mref",
        builder.use("__ps"),
        aspect_call(builder, xx(builder), inner_field(builder, "sig"), "vfn_m", "ret"),
        builder.call_method(oo, "name", builder.tuple()),
        inner_field(builder, "name"),
        builder.call_method(oo, "itf", builder.tuple()),
        builder.call_method(oo, "unit", builder.tuple()),
        True,
    )


def impl_type(builder, x, j):
    """`vt_impl{id, sym, name, object, inner, methods, unit}`: an implementation class; converts to its interface."""
    _java_type(
        builder,
        x,
        j,
        "vt_impl",
        inner_field(builder, "name"),
        "vimpl_m",
        SORT_REF,
        builder.concatenate(builder.string("L"), inner_field(builder, "sym"), builder.string(";")),
        [],
        tm.can_cast_from_self(builder),
        tm.cast_from_self(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "vimpl_m"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "vimpl_m", "id"),
                        inner_field(builder, "id"),
                    ),
                )
            ),
        ),
        [
            ("id", inner_field(builder, "id")),
            ("object", inner_field(builder, "object")),
            ("inner", inner_field(builder, "inner")),
            ("methods", inner_field(builder, "methods")),
        ],
        cast_to=(
            body(
                builder,
                builder.return_(
                    is_equal(builder, xx(builder), inner_field(builder, "object"), argument(builder, "dest_type"))
                ),
            ),
            body(
                builder,
                builder.let(
                    "v",
                    tm.unwrap_code_value_method(
                        builder, cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "cv"))
                    ),
                ),
                builder.return_(
                    ok_code_value(
                        builder,
                        cv_of_val(
                            builder,
                            code_value_code(builder, builder.use("v")),
                            inner_field(builder, "object"),
                            builder.call_method(vv(builder, builder.use("v")), "src", builder.tuple()),
                            builder.call_method(vv(builder, builder.use("v")), "temp", builder.tuple()),
                        ),
                    )
                ),
            ),
        ),
    )
    accessor(builder, x, "vt_impl", "sym", string_type(builder))
    accessor(builder, x, "vt_impl", "inner", eval_type(builder))
    accessor(builder, x, "vt_impl", "unit", object_type(builder, "vunit"))


def inew_type(builder, x, j):
    """`vt_inew{ty}`: the constructor of the implementation `ty`: a new object with the inner value in its field."""
    impl = inner_field(builder, "ty")
    empty_callable(
        builder,
        x,
        "vt_inew",
        "vinew_m",
        builder.concatenate(builder.string("java constructor of "), type_description(builder, impl)),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "vinew_m"),
                    is_equal(
                        builder,
                        xx(builder),
                        impl,
                        aspect_call(builder, xx(builder), argument(builder, "other"), "vinew_m", "ty"),
                    ),
                )
            ),
        ),
        [("ty", impl)],
        body(
            builder,
            builder.let("io", reinterpret(builder, impl, "vt_impl")),
            builder.let("inner_t", builder.call_method(builder.use("io"), "inner", builder.tuple())),
            builder.let(
                "v",
                tm.unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder, xx(builder), loc(builder), builder.use("inner_t"), argument(builder, "argument")
                    ),
                ),
            ),
            builder.let("mod", xmod(builder)),
            builder.call_method(
                builder.use("mod"), "use_unit", builder.call_method(builder.use("io"), "unit", builder.tuple())
            ),
            builder.let("sym", builder.call_method(builder.use("io"), "sym", builder.tuple())),
            builder.let("out", insts_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
            builder.let("__rl", fresh_local(builder, builder.use("mod"), impl)),
            tm.push(builder, builder.use("out"), j.type_op("new", builder.use("sym"))),
            tm.push(builder, builder.use("out"), j.op("dup")),
            load(builder, builder.use("out"), builder.use("v")),
            tm.push(
                builder,
                builder.use("out"),
                j.invoke(
                    "invokespecial",
                    builder.use("sym"),
                    builder.string("<init>"),
                    builder.concatenate(
                        builder.string("("), desc_of(builder, xx(builder), builder.use("inner_t")), builder.string(")V")
                    ),
                ),
            ),
            tm.push(builder, builder.use("out"), j.local("astore", builder.use("__rl"))),
            builder.return_(
                ok_code_value(
                    builder,
                    cv_of_val(
                        builder,
                        code_of(builder, builder.use("out")),
                        impl,
                        j.src("local", index=builder.use("__rl")),
                        True,
                    ),
                )
            ),
        ),
    )


# --- throw and panic ---


def raise_types(builder, x, j):
    """`throw(v)`: the value, converted to the function's exception type (a class type), moves along the exception
    destination (the landing's label, or `athrow` out of the function); `panic(message)` throws a `java/lang/Error`
    (`tm.raise_types`)."""
    exc = builder.field(xx(builder), "current_exception_type")
    throw_call = body(
        builder,
        *tm.deferred_method(
            builder,
            code_value_type(builder),
            (
                "v",
                tm.as_eresult(
                    builder,
                    builder.module_builder.labeled(
                        "__thv",
                        builder.sequence(
                            builder.if_only(
                                builder.not_(builder.field(exc, "is_some")),
                                tm.fail_error(
                                    builder,
                                    loc(builder),
                                    "java throw: the enclosing function declares no exception type",
                                ),
                            ),
                            builder.if_only(
                                builder.not_(is_throwable(builder, xx(builder), builder.field(exc, "value"))),
                                tm.fail_error(
                                    builder,
                                    loc(builder),
                                    "java throw: the exception type must be a class or exception type",
                                ),
                            ),
                            builder.module_builder.return_to(
                                "__thv",
                                tm.must_ok(
                                    builder,
                                    cast_value(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        builder.field(exc, "value"),
                                        argument(builder, "argument"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    code_value_type(builder),
                ),
            ),
            (
                "dest",
                builder.call(
                    builder.eval_builtin("exc_dest"),
                    builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
                ),
            ),
        ),
        builder.let("mod", xmod(builder)),
        builder.let("out", insts_new(builder)),
        append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
        load(builder, builder.use("out"), builder.use("v")),
        exc_transfer(builder, j, builder.use("out"), builder.use("dest"), builder.use("mod")),
        builder.return_(
            ok_code_value(
                builder,
                builder.call(builder.eval_builtin("code_value_control_ended"), code_of(builder, builder.use("out"))),
            )
        ),
    )
    panic_call = body(
        builder,
        builder.let(
            "v",
            tm.unwrap_code_value_method(
                builder,
                cast_value(builder, xx(builder), loc(builder), string_t(builder), argument(builder, "argument")),
            ),
        ),
        builder.let("out", insts_new(builder)),
        append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
        tm.push(builder, builder.use("out"), j.type_op("new", builder.string(ERROR))),
        tm.push(builder, builder.use("out"), j.op("dup")),
        load(builder, builder.use("out"), builder.use("v")),
        tm.push(
            builder,
            builder.use("out"),
            j.invoke(
                "invokespecial",
                builder.string(ERROR),
                builder.string("<init>"),
                builder.string("(Ljava/lang/String;)V"),
            ),
        ),
        tm.push(builder, builder.use("out"), j.op("athrow")),
        builder.return_(
            ok_code_value(
                builder,
                builder.call(builder.eval_builtin("code_value_control_ended"), code_of(builder, builder.use("out"))),
            )
        ),
    )
    tm.raise_types(builder, x, "java", "v", "vebinding", throw_call, panic_call)


def exc_transfer(builder, j, out, next_opt, mod):
    """Appends the transfer of the exception on the stack: to the landing `next_opt` (`goto` its label, the
    destination recorded on the builder), or, with none, out of the function (`athrow`)."""
    return builder.if_else(
        builder.field(next_opt, "is_some"),
        builder.sequence(
            builder.call_method(mod, "dest_used", builder.field(next_opt, "value")),
            tm.push(
                builder, out, j.jump("goto", builder.call_method(mod, "label_of", builder.field(next_opt, "value")))
            ),
        ),
        tm.push(builder, out, j.op("athrow")),
    )


def hnew_type(builder, x, j):
    """`vt_hnew{cls, params}`: a JDK class's constructor: the arguments converted to `params`, then `new; dup; loads;
    invokespecial <init>`, the object in a fresh local."""
    marker = "vhnew_m"
    cls = inner_field(builder, "cls")
    self_type(
        builder,
        x,
        "vt_hnew",
        builder.concatenate(builder.string("java constructor of "), type_description(builder, cls)),
        builder.aspect_dispatch(
            lower_use(builder, marker + "_id"), aspect_id(builder, "function"), aspect_id(builder, "bind")
        ),
        tm.no_cast_from(builder),
        tm.cast_from_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), marker),
                    is_equal(
                        builder,
                        xx(builder),
                        cls,
                        aspect_call(builder, xx(builder), argument(builder, "other"), marker, "cls"),
                    ),
                )
            ),
        ),
    )
    x.append(
        builder.implement_interface(
            builder.use("vt_hnew"),
            object_type(builder, marker),
            entry("cls", cls),
            entry("parameters", inner_field(builder, "parameters")),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("vt_hnew"),
            builder.module_builder.eval_aspect_bind(),
            entry("bind", tm.bind_empty(builder, "vebinding")),
        )
    )
    tm.function_call_implementation(
        builder,
        x,
        "vt_hnew",
        inner_field(builder, "parameters"),
        cls,
        [
            builder.let("mod", xmod(builder)),
            use_unit_opt(
                builder,
                builder.use("mod"),
                builder.call_method(reinterpret(builder, cls, "vt_obj"), "unit", builder.tuple()),
            ),
            builder.let("__cn", class_of(builder, xx(builder), cls)),
        ],
        False,
        instructions_new=lambda: insts_new(builder),
        append_code=lambda out, code: append_code(builder, out, code),
        code_of=lambda insts: code_of(builder, insts),
        current_module=lambda: xmod(builder),
        operand_value_type=code_value_type(builder),
        operand_value_of=lambda cv: cv,
        operand=lambda xx_, loc_, mod_, ty_, cv: tm.must_ok(builder, cast_value(builder, xx_, loc_, ty_, cv)),
        variadic=None,
        is_void=lambda ty_: bool_false(builder),
        call_void=lambda: [],
        call_valued=lambda: (
            [
                builder.let("__rl", fresh_local(builder, xmod(builder), cls)),
                tm.push(builder, builder.use("out"), j.type_op("new", builder.use("__cn"))),
                tm.push(builder, builder.use("out"), j.op("dup")),
                builder.foreach(builder.use("args"), "__ac", load(builder, builder.use("out"), builder.use("__ac"))),
                builder.let("__pds", builder.list_new(string_type(builder))),
                builder.foreach(
                    inner_field(builder, "parameters"),
                    "__pt",
                    tm.push(builder, builder.use("__pds"), desc_of(builder, xx(builder), builder.use("__pt"))),
                ),
                tm.push(
                    builder,
                    builder.use("out"),
                    j.invoke(
                        "invokespecial",
                        builder.use("__cn"),
                        builder.string("<init>"),
                        ctor_desc(builder, builder.use("__pds")),
                    ),
                ),
                tm.push(builder, builder.use("out"), j.local("astore", builder.use("__rl"))),
            ],
            vval(builder, cls, j.src("local", index=builder.use("__rl")), True),
        ),
    )


def decls_x(builder, x, j):
    fdep_type(builder, x, j)
    static_type(builder, x, j)
    record_type(builder, x, j)
    tagged_type(builder, x, j)
    variant_type(builder, x, j)
    method_type(builder, x, j)
    declared_object_type(builder, x, j)
    mref_type(builder, x, j)
    impl_type(builder, x, j)
    inew_type(builder, x, j)
    hnew_type(builder, x, j)
    raise_types(builder, x, j)
