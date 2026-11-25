"""Jar dependencies of the java target: `java.jar{bytes}` (a host function over the bytes of a jar, called inside a
lowered block so its result is a constant: an `eval.value` lifts as itself) yields the jar as a constant of its own
type (`vt_jar` is an object that is its own type, `self_type`, answering `field` and `bind` at compile time).
`deps."pkg/Cls"` (a string key: the JVM internal name) finds `pkg/Cls.class` in the archive, decodes it
(jvm-classfile.atz over zip-read.atz) and yields the class view, a constant of its own type `vt_jcls` whose fields
are `type` (the host type: a `host_class`, or a `host_interface` when the class file is an interface), `new`
(`vt_jnew`: the constructor of a descriptor key, `deps."pkg/Cls".new."(I)V"`, a `host_new`) and `static`
(`vt_jstatic`: a static method or field by its key, `static_fn`/`static_iface_fn`/`static_field`). A missing class
entry, a key that is not a string and a member the class has not are captured errors naming what was asked. Members
are the public ones only (protected, private, package-private, synthetic and bridge members and `<clinit>` are
skipped: the target cannot extend a host class, so application code could never legally reach a protected member);
the instance methods and fields of the type merge those its superclasses and interfaces within the jar declare
(`sub.baseMethod()` resolves as in Java, invoked through the type's own class), the static members are the class's
own: a static method of an interface is a `vstatic` with `is_iface` set (its `invokestatic` holds an
`InterfaceMethodref`), a static field of an interface a plain `getstatic`. Every member is keyed by its qualified key: a method by name + descriptor
(`add(I)I`), a field by `name:desc` (`count:I`), and by its plain name too when it is the only member of that name in
its set (methods and fields together; statics apart; a plain lookup of an overloaded name is a captured error naming
the qualified keys). Descriptor types map to the target's types (primitives, `java/lang/String` -> `string`, arrays,
classes of the jar decoded recursively, any other class a member-less host class memoized per jar; generics erased);
a method's `Exceptions` attribute makes its type `fn_throws` (one exception: that type; several:
`java/lang/Throwable`). Supers and interfaces named in a class resolve through the jar when present, feeding the
application's class hierarchy for frame joins.

The jar is one unit (`vunitspec` `jar`): every type decoded from it carries the unit, recorded by the uses of its
members, constructors, `is`/`cast` and statics, so `app` ships the jar's entries only when something reached it
(`fat_jar_stmts`: the entries verbatim, directories, the manifest and signature files left out, a duplicate path a
compile error).

`java.maven_url{group, artifact, version}` is the repo1 URL of a Maven artifact's jar
(`https://repo1.maven.org/maven2/<group with / for .>/<artifact>/<version>/<artifact>-<version>.jar`) and
`java.maven{group, artifact, version, sha256}` the `source.remote.http` spec over it with the hex `sha256` digest, for
`open` (the handle's bytes go to `java.jar`); neither resolves anything: the transitive closure and the hashes are
produced outside (a lockfile of coordinates).

Limits: members inherited from classes outside the jar (the JDK) are not reachable through the jar's type (`cast` to
a hand-declared host type for those); protected members return when the target can extend host classes; a jar's
`java/lang/Object` and other foreign names are distinct types from a hand-declared `host_class` of the same name."""

from .. import target_mb as tm
from ..eco_mb import p
from ..target_mb import (
    a,
    acc,
    accessor,
    asp_iface,
    asp_id,
    body,
    def_iface,
    def_obj,
    err_cve,
    has,
    in_,
    loc,
    loc_t,
    lt,
    lv,
    method,
    mk,
    outer,
    reinterpret,
    ret_m,
    self_type,
    str_,
    t,
    ty,
    xx,
)
from .asm_tables import ACCESS
from .java_core import (
    TARGET,
    THROWABLE,
    desc_of,
    empty_needs,
    fn_type_of,
    hf,
    ret_type,
    ret_wrapper,
    staged_const,
    unit_of,
)
from .java_decls import member_t, members_t, named_hint
from .java_types import array_t, string_t

PUBLIC = ACCESS["public"]
STATIC = ACCESS["static"]
INTERFACE = ACCESS["interface"]
HIDDEN = ACCESS["bridge"] | ACCESS["synthetic"]
PRIMITIVES = {
    "B": "vt_byte",
    "C": "vt_char",
    "D": "vt_double",
    "F": "vt_float",
    "I": "vt_int",
    "J": "vt_long",
    "S": "vt_short",
    "Z": "vt_bool",
    "V": "vt_void",
}
STRING = "java/lang/String"
MANIFEST = "META-INF/MANIFEST.MF"
META_INF = "META-INF/"
SIGNATURES = [".SF", ".RSA", ".DSA", ".EC"]
JAR_KINDS = ["maven_url", "maven"]
VIEW_OBJECTS = [
    ("vt_jcls", "java jar class view"),
    ("vt_jnew", "java jar constructors"),
    ("vt_jstatic", "java jar statics"),
]
MAVEN_REPO = "https://repo1.maven.org/maven2/"


def smember_t(e):
    """A static member: `is_field` for a static field (a method otherwise), `is_iface` for a method of an interface."""
    return e.rec(
        p("key", e.mb.types_constkey()),
        p("name", str_(e)),
        p("ty", ty(e)),
        p("is_field", tm.bool_t(e)),
        p("is_iface", tm.bool_t(e)),
    )


def smembers_t(e):
    return e.list_type(smember_t(e))


def jmembers_t(e):
    """A class's qualified instance members (its own and, once inherited, its supers')."""
    return e.rec(p("methods", members_t(e)), p("fields", members_t(e)))


def view_t(e):
    """A decoded class: its host type, its constructors (keyed by descriptor) and its static members."""
    return e.rec(p("ty", ty(e)), p("ctors", members_t(e)), p("statics", smembers_t(e)))


def jar_rec_t(e):
    """A jar reached by an application, with the location of its first use."""
    return e.rec(p("jar", lt(e, "vt_jar")), p("loc", loc_t(e)))


def jar_objects(e, x, j):
    """The jar object type and the types of its class views (`vt_jcls{jar, name}`, `vt_jnew{jar, name}`,
    `vt_jstatic{jar, name}`), their identity markers (`vjar_m{id}`, `vjview_m{jar_id, name}`) and the binding of
    their constants (`vjbinding{value}`), declared ahead of the bodies that refer to them (`jar_views`)."""
    def_iface(e, x, "vjar_m", ("id", tm.unique_t(e)))
    def_iface(e, x, "vjview_m", ("jar_id", tm.unique_t(e)), ("name", str_(e)))
    def_obj(e, x, "vjbinding", "java jar constant binding", e.rec(p("value", e.mb.eval_value())))
    def_obj(
        e,
        x,
        "vt_jar",
        "java jar",
        e.rec(
            p("id", tm.unique_t(e)),
            p("bytes", j.bytes),
            p("entries", e.map_type(str_(e), e.fld(e.v("zr"), "entry_type"))),
            p("classes", e.map_type(str_(e), ty(e))),
            p("views", e.map_type(str_(e), view_t(e))),
            p("supers", e.map_type(str_(e), str_(e))),
            p("parents", e.map_type(str_(e), e.list_type(str_(e)))),
            p("members", e.map_type(str_(e), jmembers_t(e))),
            p("pending", e.list_type(str_(e))),
            p("unit", e.call(e.mb.types_option(), t(e, "vunit"))),
        ),
    )
    for obj, desc in VIEW_OBJECTS:
        def_obj(e, x, obj, desc, e.rec(p("jar", t(e, "vt_jar")), p("name", str_(e))))


def _bit(e, flags, mask):
    return e.not_(e.eq(e.mb.operator_and(flags, e.int_of(mask)), e.int_of(0)))


def _imported(e, flags):
    """Whether a member with the access flags `flags` is imported: public, not synthetic or bridge."""
    return tm.and_b(e, _bit(e, flags, PUBLIC), e.not_(_bit(e, flags, HIDDEN)))


def _str_bytes(e, s):
    """The UTF-8 bytes of the string `s` as a `list(byte)`."""
    return e.call(e.eval_builtin("bytes_to_list"), e.call(e.mb.eval_str_utf8(), s))


def _byte_at(e, bytes_, i):
    return e.call_m(e.call_m(bytes_, "get", i), "wrap", e.mb.types_int())


def _bytes_match(e, bytes_, text, from_end):
    """Whether `bytes_` (a `list(byte)`) starts (`from_end` false) or ends with the ASCII `text`."""
    n = len(text)
    len_ = e.fld(bytes_, "len")
    cond = e.mb.operator_ge(len_, e.int_of(n))
    for k, ch in enumerate(text):
        at = e.mb.operator_sub(len_, e.int_of(n - k)) if from_end else e.int_of(k)
        cond = tm.and_b(e, cond, e.eq(_byte_at(e, bytes_, at), e.int_of(ord(ch))))
    return cond


def _name_count(e, label, name, lists):
    """The number of members of `lists` named `name`."""
    n = e.v(label + "n")
    return e.mb.labeled(
        label,
        e.seq(
            e.let(label + "n", e.int_of(0)),
            *[
                e.foreach(ms, label + "m", e.if_only(e.eq(e.fld(e.v(label + "m"), "name"), name), e.incr(n)))
                for ms in lists
            ],
            e.mb.return_to(label, n),
        ),
    )


def _with_plain(e, label, out, own, lists, elem_t, plain_of):
    """Statements binding `out`: the members `own` and, for each whose name is unique across `lists`, its plain-key
    twin `plain_of(member)`."""
    m = e.v(label + "p")
    return [
        e.let(out, e.list_new(elem_t)),
        e.foreach(own, label + "c", tm.push(e, e.v(out), e.v(label + "c"))),
        e.foreach(
            own,
            label + "p",
            e.if_only(
                e.eq(_name_count(e, label + "k", e.fld(m, "name"), lists), e.int_of(1)),
                tm.push(e, e.v(out), plain_of(m)),
            ),
        ),
    ]


def _plain_member(e, m):
    return e.rec(
        p("key", e.mb.as_(e.fld(m, "name"), e.mb.types_constkey())),
        p("name", e.fld(m, "name")),
        p("ty", e.fld(m, "ty")),
    )


def _plain_smember(e, m):
    return e.rec(
        p("key", e.mb.as_(e.fld(m, "name"), e.mb.types_constkey())),
        p("name", e.fld(m, "name")),
        p("ty", e.fld(m, "ty")),
        p("is_field", e.fld(m, "is_field")),
        p("is_iface", e.fld(m, "is_iface")),
    )


def _key_in(e, members, key):
    return e.fld(tm.member_find(e, members, member_t(e), lambda m: e.fld(m, "key"), key), "is_some")


def jar_x(e, x, j):
    """The jar object's methods (`load`: a class decoded at its first use, memoized) and `h_jar_skip`."""
    zr_ = lambda *fs: e.lower(e.fld(e.v("zr"), *fs))  # noqa: E731
    cf_ = lambda *fs: e.lower(e.fld(e.v("cf"), *fs))  # noqa: E731
    int_t = e.mb.types_int()
    byte_t = e.mb.types_byte()
    opt_ty = e.call(e.mb.types_option(), ty(e))
    er_ty = e.call(e.mb.types_eresult(), ty(e))
    unit_t = e.tup()
    xxl = [p("xx", e.types_expr_context()), p("loc", loc_t(e))]
    entries = in_(e, "entries")
    classes = in_(e, "classes")
    views = in_(e, "views")
    wrap = lambda v: e.call_m(v, "wrap", int_t)  # noqa: E731
    cls_file = lambda n: e.cat(n, e.s(".class"))  # noqa: E731

    def self_call(method_name, **fields):
        """A call of this object's method `method_name` with the arguments `fields` after the body's `xx` and
        `loc`."""
        return e.call_m(
            outer(e),
            method_name,
            e.rec(p("xx", a(e, "xx")), p("loc", a(e, "loc")), *[p(k, v) for k, v in fields.items()]),
        )

    def check(res):
        """The eresult(()) `res` checked: its errors leave the body (an eresult method) with them."""
        return e.match_er(res, "__r", e.seq(), ret_m(e, e.eresult_errs(e.v("__rt"), e.v("__r"))))

    def ok(res_t, v):
        return ret_m(e, e.eresult_ok(res_t, v))

    def utf8_at(pool, index):
        return e.call(cf_("attr", "utf8_at"), e.tup(pool, index))

    def class_name(pool, index):
        """The name of the `Class` pool entry at `index` (a ushort)."""
        return utf8_at(
            pool,
            j.match(
                e.call(cf_("attr", "entry_at"), e.tup(pool, wrap(index))),
                "__c",
                [("Class", e.v("__c"))],
                e.mb.panic(e.s("java jar: a class reference is not a Class entry")),
            ),
        )

    # --- the jar ---
    accessor(e, x, "vt_jar", "id", tm.unique_t(e))
    accessor(e, x, "vt_jar", "bytes", j.bytes)
    accessor(e, x, "vt_jar", "entries", e.map_type(str_(e), e.fld(e.v("zr"), "entry_type")))
    accessor(e, x, "vt_jar", "supers", e.map_type(str_(e), str_(e)))
    # unit(loc): the jar's unit, made at the first class access
    method(
        e,
        x,
        "vt_jar",
        "unit",
        loc_t(e),
        t(e, "vunit"),
        body(
            e,
            e.match_of(in_(e, "unit"), "__u", None, p("some", ret_m(e, e.v("__u"))), p("none", e.seq())),
            e.let(
                "__nu",
                unit_of(
                    e,
                    j,
                    tm.sym_of(e, e.s("jar"), in_(e, "id"), "$"),
                    "jar",
                    tm.obj_value(e, "vt_jar", outer(e)),
                    empty_needs(e),
                    e.v("arg"),
                ),
            ),
            e.mb.set(in_(e, "unit"), e.opt_some(lt(e, "vunit"), e.v("__nu"))),
            ret_m(e, e.v("__nu")),
        ),
    )
    # class_type({xx, loc, name}): the host type of the class `name`: decoded from the jar when it has the class,
    # a member-less foreign class otherwise; memoized
    method(
        e,
        x,
        "vt_jar",
        "class_type",
        e.rec(*xxl, p("name", str_(e))),
        er_ty,
        body(
            e,
            e.let("__rt", ty(e)),
            e.let("__n", a(e, "name")),
            e.if_only(e.call_m(classes, "has", e.v("__n")), ok(ty(e), e.call_m(classes, "get", e.v("__n")))),
            e.if_only(
                e.call_m(entries, "has", cls_file(e.v("__n"))),
                e.seq(check(self_call("decode", name=e.v("__n"))), ok(ty(e), e.call_m(classes, "get", e.v("__n")))),
            ),
            e.let(
                "__sh",
                e.mb.as_(
                    mk(
                        e,
                        "vt_obj",
                        p("id", tm.fresh_unique(e)),
                        p("name", e.v("__n")),
                        p("host", e.mb.as_(e.b(True), tm.bool_t(e))),
                        p("itf", e.mb.as_(e.b(False), tm.bool_t(e))),
                        p("methods", e.list_new(member_t(e))),
                        p("fields", e.list_new(member_t(e))),
                        p("unit", e.opt_none(lt(e, "vunit"))),
                    ),
                    ty(e),
                ),
            ),
            e.call_m(classes, "put", e.tup(e.v("__n"), e.v("__sh"))),
            ok(ty(e), e.v("__sh")),
        ),
    )
    # desc_type({xx, loc, desc, at}): the type the descriptor bytes `desc` hold at `at`, and where it ends
    dt_t = e.rec(p("ty", ty(e)), p("end", int_t))
    er_dt = e.call(e.mb.types_eresult(), dt_t)
    fail_dt = tm.fail_er(e, dt_t, a(e, "loc"))
    d, i = e.v("__d"), e.v("__i")
    prim_arms = [
        e.if_only(
            e.eq(e.v("__ch"), e.int_of(ord(ch))),
            ok(
                dt_t,
                e.rec(
                    p("ty", e.mb.as_(tm.mk_arg(e, obj, e.tup()), ty(e))), p("end", e.mb.operator_add(i, e.int_of(1)))
                ),
            ),
        )
        for ch, obj in PRIMITIVES.items()
    ]
    method(
        e,
        x,
        "vt_jar",
        "desc_type",
        e.rec(*xxl, p("desc", e.list_type(byte_t)), p("at", int_t)),
        er_dt,
        body(
            e,
            e.let("__rt", dt_t),
            e.let("__d", a(e, "desc")),
            e.let("__i", a(e, "at")),
            e.if_only(e.mb.operator_ge(i, e.fld(d, "len")), fail_dt("java jar: a descriptor ends early")),
            e.let("__ch", _byte_at(e, d, i)),
            *prim_arms,
            e.if_only(
                e.eq(e.v("__ch"), e.int_of(ord("["))),
                e.seq(
                    e.let(
                        "__el",
                        tm.unwrap_m(e, self_call("desc_type", desc=d, at=e.mb.operator_add(i, e.int_of(1))), dt_t),
                    ),
                    ok(
                        dt_t,
                        e.rec(
                            p(
                                "ty",
                                array_t(e, e.fld(e.v("__el"), "ty"), desc_of(e, a(e, "xx"), e.fld(e.v("__el"), "ty"))),
                            ),
                            p("end", e.fld(e.v("__el"), "end")),
                        ),
                    ),
                ),
            ),
            e.if_only(
                e.not_(e.eq(e.v("__ch"), e.int_of(ord("L")))),
                fail_dt("java jar: a descriptor holds an unknown type character"),
            ),
            e.let("__nb", e.list_new(byte_t)),
            e.let("__j", e.mb.operator_add(i, e.int_of(1))),
            j.L.while_(
                "__ln",
                tm.and_b(
                    e,
                    e.mb.operator_lt(e.v("__j"), e.fld(d, "len")),
                    e.not_(e.eq(_byte_at(e, d, e.v("__j")), e.int_of(ord(";")))),
                ),
                tm.push(e, e.v("__nb"), e.call_m(d, "get", e.v("__j"))),
                e.incr(e.v("__j")),
            ),
            e.if_only(e.mb.operator_ge(e.v("__j"), e.fld(d, "len")), fail_dt("java jar: a descriptor ends early")),
            e.let(
                "__cn",
                e.match_of(
                    e.call(e.eval_builtin("str_from_utf8"), e.v("__nb")),
                    "__s",
                    None,
                    p("some", e.v("__s")),
                    p("none", fail_dt("java jar: a descriptor holds a class name that is not UTF-8")),
                ),
            ),
            e.let("__end", e.mb.operator_add(e.v("__j"), e.int_of(1))),
            e.if_only(e.eq(e.v("__cn"), e.s(STRING)), ok(dt_t, e.rec(p("ty", string_t(e)), p("end", e.v("__end"))))),
            ok(
                dt_t,
                e.rec(p("ty", tm.unwrap_m(e, self_call("class_type", name=e.v("__cn")), dt_t)), p("end", e.v("__end"))),
            ),
        ),
    )
    # fn_of({xx, loc, desc, throws}): the function type of the method descriptor `desc`
    fail_ty = tm.fail_er(e, ty(e), a(e, "loc"))
    method(
        e,
        x,
        "vt_jar",
        "fn_of",
        e.rec(*xxl, p("desc", str_(e)), p("throws", opt_ty)),
        er_ty,
        body(
            e,
            e.let("__rt", ty(e)),
            e.let("__d", _str_bytes(e, a(e, "desc"))),
            e.if_only(
                tm.or_b(
                    e,
                    e.eq(e.fld(d, "len"), e.int_of(0)),
                    e.not_(e.eq(_byte_at(e, d, e.int_of(0)), e.int_of(ord("(")))),
                ),
                fail_ty("java jar: a method descriptor must start with ("),
            ),
            e.let("__ps", e.list_new(ty(e))),
            e.let("__i", e.int_of(1)),
            j.L.while_(
                "__fp",
                tm.and_b(
                    e,
                    e.mb.operator_lt(i, e.fld(d, "len")),
                    e.not_(e.eq(_byte_at(e, d, i), e.int_of(ord(")")))),
                ),
                e.let("__pt", tm.unwrap_m(e, self_call("desc_type", desc=d, at=i), ty(e))),
                tm.push(e, e.v("__ps"), e.fld(e.v("__pt"), "ty")),
                e.mb.set(i, e.fld(e.v("__pt"), "end")),
            ),
            e.if_only(e.mb.operator_ge(i, e.fld(d, "len")), fail_ty("java jar: a method descriptor ends early")),
            e.let(
                "__r",
                tm.unwrap_m(e, self_call("desc_type", desc=d, at=e.mb.operator_add(i, e.int_of(1))), ty(e)),
            ),
            ok(ty(e), fn_type_of(e, a(e, "xx"), e.v("__ps"), e.fld(e.v("__r"), "ty"), a(e, "throws"))),
        ),
    )
    # member_type({xx, loc, desc}): the type of a field descriptor
    method(
        e,
        x,
        "vt_jar",
        "member_type",
        e.rec(*xxl, p("desc", str_(e))),
        er_ty,
        body(
            e,
            e.let("__rt", ty(e)),
            e.let("__d", _str_bytes(e, a(e, "desc"))),
            e.let("__r", tm.unwrap_m(e, self_call("desc_type", desc=d, at=e.int_of(0)), ty(e))),
            e.if_only(
                e.not_(e.eq(e.fld(e.v("__r"), "end"), e.fld(d, "len"))),
                fail_ty("java jar: a field descriptor has trailing characters"),
            ),
            ok(ty(e), e.fld(e.v("__r"), "ty")),
        ),
    )
    # decode({xx, loc, name}): the class `name` (an entry of the jar) decoded: its shell memoized first (cycles end
    # there), its supers and interfaces resolved, its own members typed; queued for `inherit`
    er_unit = tm.unit_er_t(e)
    fail_u = tm.fail_er(e, unit_t, a(e, "loc"))
    n = e.v("__n")
    c = e.v("__c")
    pool = e.v("__pool")

    def jar_error(text):
        return fail_u(e.cat(e.s("java jar: "), n, e.s(".class: "), text))

    def resolve_parent(name_v):
        """Statements resolving a super or interface `name_v` of the class through the jar when it has it."""
        return e.if_only(
            e.call_m(entries, "has", cls_file(name_v)),
            e.seq(check(self_call("class_type", name=name_v)), tm.push(e, e.v("__pa"), name_v)),
        )

    def member(key, name_v, ty_v):
        return e.rec(p("key", e.mb.as_(key, e.mb.types_constkey())), p("name", name_v), p("ty", ty_v))

    def smember(key, name_v, ty_v, is_field, is_iface):
        return e.rec(
            p("key", e.mb.as_(key, e.mb.types_constkey())),
            p("name", name_v),
            p("ty", ty_v),
            p("is_field", e.mb.as_(e.b(is_field), tm.bool_t(e))),
            p("is_iface", is_iface),
        )

    m = e.v("__m")
    f = e.v("__f")
    method(
        e,
        x,
        "vt_jar",
        "decode",
        e.rec(*xxl, p("name", str_(e))),
        er_unit,
        body(
            e,
            e.let("__rt", unit_t),
            e.let("__n", a(e, "name")),
            e.let("__u", e.call_m(outer(e), "unit", a(e, "loc"))),
            e.let(
                "__cb",
                e.mb.try_catch_finally(
                    e.call(zr_("entry_bytes"), e.tup(in_(e, "bytes"), e.call_m(entries, "get", cls_file(n)))),
                    ("__ze", zr_("error", "type"), jar_error(e.call(zr_("error", "text"), e.v("__ze")))),
                    None,
                ),
            ),
            e.let(
                "__c",
                e.mb.try_catch_finally(
                    e.call(cf_("read_class"), e.v("__cb")),
                    (
                        "__ce",
                        cf_("error_type"),
                        jar_error(e.call(e.lower(e.fld(e.v("ibd"), "error", "text")), e.v("__ce"))),
                    ),
                    None,
                ),
            ),
            e.let("__pool", e.fld(c, "constant_pool")),
            e.let("__itf", _bit(e, wrap(e.fld(c, "access_flags")), INTERFACE)),
            e.let(
                "__sh",
                e.mb.as_(
                    mk(
                        e,
                        "vt_obj",
                        p("id", tm.fresh_unique(e)),
                        p("name", n),
                        p("host", e.mb.as_(e.b(True), tm.bool_t(e))),
                        p("itf", e.v("__itf")),
                        p("methods", e.list_new(member_t(e))),
                        p("fields", e.list_new(member_t(e))),
                        p("unit", e.opt_some(lt(e, "vunit"), e.v("__u"))),
                    ),
                    ty(e),
                ),
            ),
            e.call_m(classes, "put", e.tup(n, e.v("__sh"))),
            # the hierarchy: the superclass (recorded for frame joins), the interfaces; those in the jar decoded
            e.let("__pa", e.list_new(str_(e))),
            e.if_only(
                e.not_(e.eq(wrap(e.fld(c, "super_class")), e.int_of(0))),
                e.seq(
                    e.let("__sn", class_name(pool, e.fld(c, "super_class"))),
                    e.call_m(in_(e, "supers"), "put", e.tup(n, e.v("__sn"))),
                    resolve_parent(e.v("__sn")),
                ),
            ),
            e.foreach(
                e.fld(c, "interfaces"),
                "__ii",
                e.seq(e.let("__in", class_name(pool, e.v("__ii"))), resolve_parent(e.v("__in"))),
            ),
            e.call_m(in_(e, "parents"), "put", e.tup(n, e.v("__pa"))),
            tm.push(e, in_(e, "pending"), n),
            # the members
            e.let("__ms", e.list_new(member_t(e))),
            e.let("__fs", e.list_new(member_t(e))),
            e.let("__ct", e.list_new(member_t(e))),
            e.let("__st", e.list_new(smember_t(e))),
            e.foreach(
                e.fld(c, "methods"),
                "__m",
                e.seq(
                    e.let("__mf", wrap(e.fld(m, "access_flags"))),
                    e.let("__mn", utf8_at(pool, e.fld(m, "name_index"))),
                    e.if_only(
                        tm.and_b(e, _imported(e, e.v("__mf")), e.not_(e.eq(e.v("__mn"), e.s("<clinit>")))),
                        e.seq(
                            e.let("__md", utf8_at(pool, e.fld(m, "descriptor_index"))),
                            e.let("__th", e.opt_none(ty(e))),
                            e.foreach(
                                e.fld(m, "attributes"),
                                "__at",
                                e.seq(
                                    e.let(
                                        "__ab",
                                        e.mb.try_catch_finally(
                                            e.call(cf_("attr", "attr_decode"), e.tup(pool, e.v("__at"))),
                                            (
                                                "__ae",
                                                cf_("error_type"),
                                                jar_error(
                                                    e.call(e.lower(e.fld(e.v("ibd"), "error", "text")), e.v("__ae"))
                                                ),
                                            ),
                                            None,
                                        ),
                                    ),
                                    j.match(
                                        e.v("__ab"),
                                        "__ex",
                                        [
                                            (
                                                "Exceptions",
                                                e.seq(
                                                    e.let("__exs", e.fld(e.v("__ex"), "v", "exceptions")),
                                                    e.if_only(
                                                        e.eq(e.fld(e.v("__exs"), "len"), e.int_of(1)),
                                                        e.mb.set(
                                                            e.v("__th"),
                                                            e.opt_some(
                                                                ty(e),
                                                                tm.unwrap_m(
                                                                    e,
                                                                    self_call(
                                                                        "class_type",
                                                                        name=class_name(
                                                                            pool,
                                                                            e.call_m(e.v("__exs"), "get", e.int_of(0)),
                                                                        ),
                                                                    ),
                                                                    unit_t,
                                                                ),
                                                            ),
                                                        ),
                                                    ),
                                                    e.if_only(
                                                        e.mb.operator_gt(e.fld(e.v("__exs"), "len"), e.int_of(1)),
                                                        e.mb.set(
                                                            e.v("__th"),
                                                            e.opt_some(
                                                                ty(e),
                                                                tm.unwrap_m(
                                                                    e,
                                                                    self_call("class_type", name=e.s(THROWABLE)),
                                                                    unit_t,
                                                                ),
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            )
                                        ],
                                        e.seq(),
                                    ),
                                ),
                            ),
                            e.let(
                                "__fty",
                                tm.unwrap_m(e, self_call("fn_of", desc=e.v("__md"), throws=e.v("__th")), unit_t),
                            ),
                            e.if_else(
                                e.eq(e.v("__mn"), e.s("<init>")),
                                tm.push(e, e.v("__ct"), member(e.v("__md"), e.v("__md"), e.v("__fty"))),
                                e.if_else(
                                    _bit(e, e.v("__mf"), STATIC),
                                    tm.push(
                                        e,
                                        e.v("__st"),
                                        smember(
                                            e.cat(e.v("__mn"), e.v("__md")),
                                            e.v("__mn"),
                                            e.v("__fty"),
                                            False,
                                            e.v("__itf"),
                                        ),
                                    ),
                                    tm.push(
                                        e,
                                        e.v("__ms"),
                                        member(e.cat(e.v("__mn"), e.v("__md")), e.v("__mn"), e.v("__fty")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.foreach(
                e.fld(c, "fields"),
                "__f",
                e.seq(
                    e.let("__ff", wrap(e.fld(f, "access_flags"))),
                    e.if_only(
                        _imported(e, e.v("__ff")),
                        e.seq(
                            e.let("__fn", utf8_at(pool, e.fld(f, "name_index"))),
                            e.let("__fd", utf8_at(pool, e.fld(f, "descriptor_index"))),
                            e.let("__fk", e.cat(e.v("__fn"), e.s(":"), e.v("__fd"))),
                            e.let("__fty", tm.unwrap_m(e, self_call("member_type", desc=e.v("__fd")), unit_t)),
                            e.if_else(
                                _bit(e, e.v("__ff"), STATIC),
                                tm.push(
                                    e,
                                    e.v("__st"),
                                    smember(
                                        e.v("__fk"),
                                        e.v("__fn"),
                                        e.v("__fty"),
                                        True,
                                        e.mb.as_(e.b(False), tm.bool_t(e)),
                                    ),
                                ),
                                tm.push(e, e.v("__fs"), member(e.v("__fk"), e.v("__fn"), e.v("__fty"))),
                            ),
                        ),
                    ),
                ),
            ),
            e.call_m(in_(e, "members"), "put", e.tup(n, e.rec(p("methods", e.v("__ms")), p("fields", e.v("__fs"))))),
            *_with_plain(e, "__sp", "__sa", e.v("__st"), [e.v("__st")], smember_t(e), lambda sm: _plain_smember(e, sm)),
            e.call_m(
                views, "put", e.tup(n, e.rec(p("ty", e.v("__sh")), p("ctors", e.v("__ct")), p("statics", e.v("__sa"))))
            ),
            ok(unit_t, e.tup()),
        ),
    )
    # inherit(()): the classes decoded since the last access complete their instance members with their parents'
    # (queued parents first, so a parent's merged members are final when its subclass merges them), then get
    # their plain keys and their members set
    pn = e.v("__pn")
    x.append(
        e.method_impl(
            e.v("vt_jar"),
            "inherit",
            e.tup(),
            e.option_type_none(),
            e.mb.opt_none_type(),
            e.stage(
                e.seq(
                    e.foreach(
                        in_(e, "pending"),
                        "__pn",
                        e.seq(
                            e.let("__own", e.call_m(in_(e, "members"), "get", pn)),
                            e.let("__qm", e.list_new(member_t(e))),
                            e.let("__qf", e.list_new(member_t(e))),
                            e.foreach(e.fld(e.v("__own"), "methods"), "__om", tm.push(e, e.v("__qm"), e.v("__om"))),
                            e.foreach(e.fld(e.v("__own"), "fields"), "__of", tm.push(e, e.v("__qf"), e.v("__of"))),
                            e.foreach(
                                e.call_m(in_(e, "parents"), "get", pn),
                                "__pa",
                                e.seq(
                                    e.let("__pm", e.call_m(in_(e, "members"), "get", e.v("__pa"))),
                                    e.foreach(
                                        e.fld(e.v("__pm"), "methods"),
                                        "__im",
                                        e.if_only(
                                            e.not_(_key_in(e, e.v("__qm"), e.fld(e.v("__im"), "key"))),
                                            tm.push(e, e.v("__qm"), e.v("__im")),
                                        ),
                                    ),
                                    e.foreach(
                                        e.fld(e.v("__pm"), "fields"),
                                        "__if",
                                        e.if_only(
                                            e.not_(_key_in(e, e.v("__qf"), e.fld(e.v("__if"), "key"))),
                                            tm.push(e, e.v("__qf"), e.v("__if")),
                                        ),
                                    ),
                                ),
                            ),
                            e.call_m(
                                in_(e, "members"),
                                "put",
                                e.tup(pn, e.rec(p("methods", e.v("__qm")), p("fields", e.v("__qf")))),
                            ),
                            *_with_plain(
                                e,
                                "__mp",
                                "__fm",
                                e.v("__qm"),
                                [e.v("__qm"), e.v("__qf")],
                                member_t(e),
                                lambda mm: _plain_member(e, mm),
                            ),
                            *_with_plain(
                                e,
                                "__fp",
                                "__ff",
                                e.v("__qf"),
                                [e.v("__qm"), e.v("__qf")],
                                member_t(e),
                                lambda mm: _plain_member(e, mm),
                            ),
                            e.call_m(
                                reinterpret(e, e.call_m(classes, "get", pn), "vt_obj"),
                                "set_members",
                                e.rec(p("methods", e.v("__fm")), p("fields", e.v("__ff")), p("unit", in_(e, "unit"))),
                            ),
                        ),
                    ),
                    e.mb.set(in_(e, "pending"), e.list_new(str_(e))),
                )
            ),
        )
    )
    # load({xx, loc, name}): the class `name` of the jar (an entry) decoded at its first use
    er_view = e.call(e.mb.types_eresult(), view_t(e))
    fail_v = tm.fail_er(e, view_t(e), a(e, "loc"))
    method(
        e,
        x,
        "vt_jar",
        "load",
        e.rec(*xxl, p("name", str_(e))),
        er_view,
        body(
            e,
            e.let("__rt", view_t(e)),
            e.let("__n", a(e, "name")),
            e.if_only(
                e.not_(e.call_m(views, "has", n)),
                e.seq(
                    e.if_only(
                        e.not_(e.call_m(entries, "has", cls_file(n))),
                        fail_v(e.cat(e.s("java jar: no entry "), n, e.s(".class"))),
                    ),
                    e.match_er(
                        self_call("decode", name=n),
                        "__r",
                        e.call_m(outer(e), "inherit", e.tup()),
                        e.seq(
                            e.mb.set(in_(e, "pending"), e.list_new(str_(e))),
                            ret_m(e, e.eresult_errs(view_t(e), e.v("__r"))),
                        ),
                    ),
                ),
            ),
            ok(view_t(e), e.call_m(views, "get", n)),
        ),
    )
    # h_jar_skip(name): whether a jar entry is left out of the application: directories, the manifest, signatures
    tm.fn_def(e, x, TARGET, "h_jar_skip", j.str, j.bool)
    nb = e.v("__nb")
    tm.fn_impl(
        e,
        x,
        "h_jar_skip",
        e.mb.labeled(
            "__js",
            e.seq(
                e.let("__nb", _str_bytes(e, e.v("arg"))),
                e.if_only(_bytes_match(e, nb, "/", True), e.mb.return_to("__js", e.mb.as_(e.b(True), j.bool))),
                e.if_only(e.eq(e.v("arg"), e.s(MANIFEST)), e.mb.return_to("__js", e.mb.as_(e.b(True), j.bool))),
                e.if_only(
                    _bytes_match(e, nb, META_INF, False),
                    e.seq(
                        *[
                            e.if_only(
                                _bytes_match(e, nb, suffix, True), e.mb.return_to("__js", e.mb.as_(e.b(True), j.bool))
                            )
                            for suffix in SIGNATURES
                        ]
                    ),
                ),
                e.mb.return_to("__js", e.mb.as_(e.b(False), j.bool)),
            ),
        ),
    )
    jar_views(e, x)


def _self_value(e, inst):
    """The object `inst`, an object that is its own type (`self_type`), as the constant `eval.value` of that type: a
    `value_object_const` whose type and data are both `inst`, so a field access on the constant reaches the object's
    `field` aspect, which reads the object back from the value (`value_obj`)."""
    return e.call(e.eval_builtin("value_object_const"), e.rec(p("type", e.mb.as_(inst, ty(e))), p("data", inst)))


def _ret_self(e, obj, bind, *fields):
    """The statement returning a fresh `obj` of `fields` (bound as `bind`) as the body's constant result."""
    return e.seq(
        e.let(bind, mk(e, obj, *fields)),
        ret_m(e, tm.ok_cve(e, tm.cv_of(e, tm.code_none(e, loc(e)), _self_value(e, e.v(bind))))),
    )


def _key_name(e, what):
    """Statements of a `field` body binding `__kn` to the string the field key spells; another kind of key is the
    error (`what` is reached by a string key)."""
    return [
        e.let(
            "__kn",
            e.match_of(
                e.call(e.eval_builtin("constkey_str"), a(e, "key")),
                "__ks",
                None,
                p("some", e.v("__ks")),
                p(
                    "none",
                    ret_m(
                        e,
                        err_cve(
                            e,
                            loc(e),
                            e.cat(
                                e.s("java jar: " + what + " is reached by a string key, not "),
                                tm.key_str(e, a(e, "key")),
                            ),
                        ),
                    ),
                ),
            ),
        )
    ]


def jar_views(e, x):
    """The jar and its class views as the types of constants: `vt_jar`, `vt_jcls`, `vt_jnew` and `vt_jstatic` are
    their own types (`self_type`), each answering `field` (the lookups: a view's object read back from the constant,
    its class loaded through the jar, memoized) and `bind` (a `vjbinding`, whose use yields the constant again); two
    are equal when they are of one kind over the same jar (by id) and class (by name); a value converts to its own
    type only."""
    jar_ = lambda v: e.call_m(v, "jar", e.tup())  # noqa: E731
    name_ = lambda v: e.call_m(v, "name", e.tup())  # noqa: E731
    other = a(e, "other")
    found = e.v("__fd")

    def load(jar_v, name_v):
        return e.call_m(jar_v, "load", e.rec(p("xx", xx(e)), p("loc", loc(e)), p("name", name_v)))

    def self_obj(obj):
        return tm.value_obj(e, obj, tm.cve_value(e, a(e, "value")))

    def define(obj, desc, marker, is_equal_, field_body):
        self_type(
            e,
            x,
            obj,
            desc,
            e.aspect_dispatch(asp_id(e, "field"), asp_id(e, "bind"), lv(e, marker + "_id")),
            tm.can_cast_from_self(e),
            tm.cast_from_self(e),
            tm.no_cast_to(e),
            tm.cast_to_panic(e),
            is_equal_,
        )
        x.append(
            e.impl_interface(
                e.v(obj),
                e.mb.eval_aspect_bind(),
                p(
                    "bind",
                    e.eresult_ok(
                        e.mb.types_bind_result(),
                        e.call(
                            e.mb.eval_bind_result(),
                            e.rec(
                                p("code", tm.cve_code(e, a(e, "cv"))),
                                p("binding", mk(e, "vjbinding", p("value", tm.cve_value(e, a(e, "cv"))))),
                            ),
                        ),
                    ),
                ),
            )
        )
        x.append(e.impl_interface(e.v(obj), asp_iface(e, "field"), p("field", field_body)))

    def view_eq():
        return body(
            e,
            e.ret(
                tm.and_b(
                    e,
                    has(e, xx(e), other, "vjview_m"),
                    tm.and_b(
                        e,
                        e.eq(e.call_m(in_(e, "jar"), "id", e.tup()), acc(e, xx(e), other, "vjview_m", "jar_id")),
                        e.eq(in_(e, "name"), acc(e, xx(e), other, "vjview_m", "name")),
                    ),
                )
            ),
        )

    def no_member(view, what, tail):
        return e.ret(
            err_cve(
                e,
                loc(e),
                e.cat(e.s("java jar: the class "), name_(view), e.s(" has no " + what + " "), e.v("__kn"), tail),
            ),
        )

    # the binding of a constant of these types: its use is the constant again, dropping it is nothing
    x.append(
        e.impl_interface(
            e.v("vjbinding"),
            e.mb.eval_binding(),
            p("use", tm.ok_cve(e, tm.cv_of(e, tm.code_none(e, loc(e)), in_(e, "value")))),
            p("drop", e.eresult_ok(e.mb.types_code(), tm.code_none(e, loc(e)))),
            p("fork", outer(e)),
            p("merge", e.eresult_ok(e.mb.eval_binding(), outer(e))),
        )
    )
    # the jar: `deps."pkg/Cls"` loads the class (decoded at its first use) and yields its view
    x.append(e.impl_interface(e.v("vt_jar"), t(e, "vjar_m"), p("id", in_(e, "id"))))
    define(
        "vt_jar",
        e.s("java jar"),
        "vjar_m",
        body(
            e,
            e.ret(
                tm.and_b(
                    e,
                    has(e, xx(e), other, "vjar_m"),
                    e.eq(in_(e, "id"), acc(e, xx(e), other, "vjar_m", "id")),
                )
            ),
        ),
        body(
            e,
            e.let("__jar", self_obj("vt_jar")),
            *_key_name(e, "a class of a jar"),
            e.match_er(
                load(e.v("__jar"), e.v("__kn")),
                "__r",
                e.seq(),
                ret_m(e, e.eresult_errs(e.mb.types_cve(), e.v("__r"))),
            ),
            _ret_self(e, "vt_jcls", "__cv", p("jar", e.v("__jar")), p("name", e.v("__kn"))),
        ),
    )
    for obj, _ in VIEW_OBJECTS:
        accessor(e, x, obj, "jar", t(e, "vt_jar"))
        accessor(e, x, obj, "name", str_(e))
        x.append(
            e.impl_interface(
                e.v(obj),
                t(e, "vjview_m"),
                p("jar_id", e.call_m(in_(e, "jar"), "id", e.tup())),
                p("name", in_(e, "name")),
            )
        )
    # the class view: `type`, `new`, `static`
    c = e.v("__c")
    define(
        "vt_jcls",
        e.cat(e.s("java jar class "), in_(e, "name")),
        "vjview_m",
        view_eq(),
        body(
            e,
            e.let("__c", self_obj("vt_jcls")),
            *_key_name(e, "a member set of a class view"),
            e.if_only(
                e.eq(e.v("__kn"), e.s("type")),
                e.seq(
                    e.let("__v", tm.unwrap_cve_m(e, load(jar_(c), name_(c)))),
                    ret_type(e, e.fld(e.v("__v"), "ty")),
                ),
            ),
            e.if_only(
                e.eq(e.v("__kn"), e.s("new")),
                _ret_self(e, "vt_jnew", "__nv", p("jar", jar_(c)), p("name", name_(c))),
            ),
            e.if_only(
                e.eq(e.v("__kn"), e.s("static")),
                _ret_self(e, "vt_jstatic", "__sv", p("jar", jar_(c)), p("name", name_(c))),
            ),
            e.ret(
                err_cve(
                    e,
                    loc(e),
                    e.cat(
                        e.s("java jar: the class view of "),
                        name_(c),
                        e.s(" has no field "),
                        e.v("__kn"),
                        e.s("; its fields are type, new and static"),
                    ),
                )
            ),
        ),
    )
    # the constructors: by descriptor key
    h = e.v("__h")
    define(
        "vt_jnew",
        e.cat(e.s("java jar constructors of "), in_(e, "name")),
        "vjview_m",
        view_eq(),
        body(
            e,
            e.let("__h", self_obj("vt_jnew")),
            *_key_name(e, "a constructor"),
            e.let("__v", tm.unwrap_cve_m(e, load(jar_(h), name_(h)))),
            e.match_of(
                tm.member_find(e, e.fld(e.v("__v"), "ctors"), member_t(e), lambda mm: e.fld(mm, "key"), a(e, "key")),
                "__fd",
                None,
                p(
                    "some",
                    ret_wrapper(
                        e,
                        mk(
                            e,
                            "vt_hnew",
                            p("cls", e.fld(e.v("__v"), "ty")),
                            p("params", acc(e, xx(e), e.fld(found, "m", "ty"), "vfn_m", "params")),
                        ),
                    ),
                ),
                p("none", e.seq()),
            ),
            e.let("__ks", e.list_new(e.mb.types_constkey())),
            e.foreach(e.fld(e.v("__v"), "ctors"), "__ck", tm.push(e, e.v("__ks"), e.fld(e.v("__ck"), "key"))),
            no_member(
                h, "constructor", e.cat(e.s("; its constructors are keyed "), tm.keys_joined(e, e.v("__ks"), ", "))
            ),
        ),
    )
    # the statics: a method or field by its qualified key, or its plain name when unique
    define(
        "vt_jstatic",
        e.cat(e.s("java jar statics of "), in_(e, "name")),
        "vjview_m",
        view_eq(),
        body(
            e,
            e.let("__h", self_obj("vt_jstatic")),
            *_key_name(e, "a static member"),
            e.let("__v", tm.unwrap_cve_m(e, load(jar_(h), name_(h)))),
            e.match_of(
                tm.member_find(e, e.fld(e.v("__v"), "statics"), smember_t(e), lambda sm: e.fld(sm, "key"), a(e, "key")),
                "__fd",
                None,
                p(
                    "some",
                    ret_wrapper(
                        e,
                        mk(
                            e,
                            "vstatic",
                            p("owner", name_(h)),
                            p("name", e.fld(found, "m", "name")),
                            p("ty", e.fld(found, "m", "ty")),
                            p("is_field", e.fld(found, "m", "is_field")),
                            p("is_iface", e.fld(found, "m", "is_iface")),
                            p("unit", e.opt_some(lt(e, "vunit"), e.call_m(jar_(h), "unit", loc(e)))),
                        ),
                    ),
                ),
                p("none", e.seq()),
            ),
            no_member(h, "static", named_hint(e, a(e, "key"), [e.fld(e.v("__v"), "statics")])),
        ),
    )


def fat_jar_stmts(e, j, jrecs, entries, apc):
    """Statements of `app` adding the entries of the jars `jrecs` (`jar_rec_t` values) to the application's
    `entries` verbatim (the raw data with its method, CRC and sizes): directories, the manifest and signature files
    are left out; an entry whose path another jar or a class of the application holds is a compile error (gathered
    in `apc`) at the jar's location, as is a jar whose entry cannot be read."""
    zr_ = lambda *fs: e.lower(e.fld(e.v("zr"), *fs))  # noqa: E731
    names = e.v("__names")
    jr = e.v("__jr")
    en = e.v("__en")
    ent = e.v("__ent")

    def out(loc_, msg):
        return tm._err_out(e, loc_, msg, lambda errs: e.foreach(errs, "__ce", e.push(e.v(apc), e.v("__ce"))))

    return [
        e.let("__names", e.map_new(j.str, j.str)),
        e.foreach(
            entries, "__ae", e.call_m(names, "put", e.tup(e.fld(e.v("__ae"), "name"), e.fld(e.v("__ae"), "name")))
        ),
        e.foreach(
            jrecs,
            "__jr",
            e.seq(
                e.let("__jb", e.call_m(e.fld(jr, "jar"), "bytes", e.tup())),
                e.foreach(
                    e.call_m(e.fld(jr, "jar"), "entries", e.tup()),
                    "__je",
                    e.seq(
                        e.let("__en", e.fld(e.v("__je"), "key")),
                        e.let("__ent", e.fld(e.v("__je"), "value")),
                        e.if_only(
                            e.not_(hf(e, "h_jar_skip", en)),
                            e.if_else(
                                e.call_m(names, "has", en),
                                out(
                                    e.fld(jr, "loc"),
                                    e.cat(
                                        e.s("java app: the jar entry "),
                                        en,
                                        e.s(" is in another jar, or is a class of the application"),
                                    ),
                                ),
                                e.seq(
                                    e.call_m(names, "put", e.tup(en, en)),
                                    e.mb.try_catch_finally(
                                        e.seq(
                                            e.let("__raw", e.call(zr_("entry_raw"), e.tup(e.v("__jb"), ent))),
                                            tm.push(
                                                e,
                                                entries,
                                                e.mb.as_(
                                                    e.rec(
                                                        p("name", en),
                                                        p("method", e.fld(ent, "method")),
                                                        p("crc", e.fld(ent, "crc")),
                                                        p("csize", e.fld(ent, "csize")),
                                                        p("usize", e.fld(ent, "usize")),
                                                        p("data", e.v("__raw")),
                                                    ),
                                                    e.lower(e.fld(e.v("jar"), "entry_type")),
                                                ),
                                            ),
                                        ),
                                        (
                                            "__ze",
                                            zr_("error", "type"),
                                            out(
                                                e.fld(jr, "loc"),
                                                e.cat(
                                                    e.s("java app: the jar entry "),
                                                    en,
                                                    e.s(": "),
                                                    e.call(zr_("error", "text"), e.v("__ze")),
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


def _maven_url_stmts(e, arg, bind):
    """Statements binding `bind` to the repo1 URL of the jar of the Maven coordinates `arg("group")`,
    `arg("artifact")`, `arg("version")` (host strings): the group's dots become path separators."""
    byte_t = e.mb.types_byte()
    return [
        e.let("__gb", e.list_new(byte_t)),
        e.foreach(
            _str_bytes(e, arg("group")),
            "__gc",
            tm.push(
                e,
                e.v("__gb"),
                e.if_else(
                    e.eq(e.call_m(e.v("__gc"), "wrap", e.mb.types_int()), e.int_of(ord("."))),
                    e.call_m(e.int_of(ord("/")), "wrap", byte_t),
                    e.v("__gc"),
                ),
            ),
        ),
        e.let(
            "__gp",
            e.match_of(
                e.call(e.eval_builtin("str_from_utf8"), e.v("__gb")),
                "__gs",
                None,
                p("some", e.v("__gs")),
                p("none", e.mb.panic(e.s("java maven: a group with its dots replaced is not UTF-8"))),
            ),
        ),
        e.let(
            bind,
            e.cat(
                e.s(MAVEN_REPO),
                e.v("__gp"),
                e.s("/"),
                arg("artifact"),
                e.s("/"),
                arg("version"),
                e.s("/"),
                arg("artifact"),
                e.s("-"),
                arg("version"),
                e.s(".jar"),
            ),
        ),
    ]


def _hex_digest_stmts(e, hex_, bind, fail):
    """Statements binding `bind` to the `list(byte)` the hex text `hex_` (a host string: 64 digits, either case)
    spells; another text leaves by `fail(message)`."""
    byte_t = e.mb.types_byte()
    n = e.v("__hn")
    d = e.v("__hd")

    def between(lo, hi):
        return tm.and_b(e, e.mb.operator_ge(n, e.int_of(ord(lo))), e.mb.operator_le(n, e.int_of(ord(hi))))

    return [
        e.let("__hb", _str_bytes(e, hex_)),
        e.if_only(
            e.not_(e.eq(e.fld(e.v("__hb"), "len"), e.int_of(64))),
            fail("java maven: sha256 must be 64 hex digits"),
        ),
        e.let(bind, e.list_new(byte_t)),
        e.let("__hh", e.int_of(-1)),
        e.foreach(
            e.v("__hb"),
            "__hc",
            e.seq(
                e.let("__hn", e.call_m(e.v("__hc"), "wrap", e.mb.types_int())),
                e.let(
                    "__hd",
                    e.if_else(
                        between("0", "9"),
                        e.mb.operator_sub(n, e.int_of(ord("0"))),
                        e.if_else(
                            between("a", "f"),
                            e.mb.operator_sub(n, e.int_of(ord("a") - 10)),
                            e.if_else(
                                between("A", "F"),
                                e.mb.operator_sub(n, e.int_of(ord("A") - 10)),
                                e.int_of(-1),
                            ),
                        ),
                    ),
                ),
                e.if_only(e.mb.operator_lt(d, e.int_of(0)), fail("java maven: sha256 holds a non-hex character")),
                e.if_else(
                    e.mb.operator_lt(e.v("__hh"), e.int_of(0)),
                    e.mb.set(e.v("__hh"), d),
                    e.seq(
                        tm.push(
                            e,
                            e.v(bind),
                            e.call_m(
                                e.mb.operator_add(e.mb.operator_mul(e.v("__hh"), e.int_of(16)), d), "wrap", byte_t
                            ),
                        ),
                        e.mb.set(e.v("__hh"), e.int_of(-1)),
                    ),
                ),
            ),
        ),
    ]


def maven_fns(e, x):
    """`java.maven_url{group, artifact, version}` (the repo1 URL of the coordinates' jar, a constant string) and
    `java.maven{group, artifact, version, sha256}` (the `source.remote.http` spec of that URL with the hex digest, for
    `open`)."""
    arg = lambda f: e.fld(e.v("df"), f)  # noqa: E731
    coords = [("group", "str"), ("artifact", "str"), ("version", "str")]

    def define(kind, fields, *stmts):
        tm.const_fn(
            e,
            x,
            kind + "_b",
            TARGET + "." + kind,
            body(e, *tm.const_arg(e, "java " + kind, a(e, "argument"), ("rec", coords + fields), "df"), *stmts),
        )

    define(
        "maven_url",
        [],
        *_maven_url_stmts(e, arg, "__url"),
        ret_m(e, tm.ok_cve(e, staged_const(e, e.lower(e.v("__url"))))),
    )
    define(
        "maven",
        [("sha256", "str")],
        *_maven_url_stmts(e, arg, "__url"),
        *_hex_digest_stmts(e, arg("sha256"), "__digest", lambda msg: ret_m(e, err_cve(e, loc(e), msg))),
        ret_m(
            e,
            tm.ok_cve(
                e,
                staged_const(
                    e,
                    e.call(
                        e.mb.builtin("source", "remote", "http"),
                        e.tup(
                            e.lower(e.v("__url")),
                            e.call(e.mb.builtin("source", "sha256"), e.lower(e.v("__digest"))),
                        ),
                    ),
                ),
            ),
        ),
    )


def jar_fns(e, x, j):
    """`java.jar{bytes}`: the jar over the archive's bytes (its directory read; a malformed archive throws zip-read's
    error) as the constant of its own type (`_self_value`; the call's block lowered, the constant is the block's
    value: an `eval.value` lifts as itself), whose fields are its class views (`jar_views`); and `maven_fns` (together
    JAR_KINDS)."""
    tm.set_func(
        e,
        x,
        TARGET,
        "jar",
        e.rec(p("bytes", j.bytes)),
        e.mb.eval_value(),
        e.seq(
            e.let(
                "__j",
                mk(
                    e,
                    "vt_jar",
                    p("id", tm.fresh_unique(e)),
                    p("bytes", a(e, "bytes")),
                    p("entries", e.call(e.lower(e.fld(e.v("zr"), "entries")), a(e, "bytes"))),
                    p("classes", e.map_new(str_(e), ty(e))),
                    p("views", e.map_new(str_(e), view_t(e))),
                    p("supers", e.map_new(str_(e), str_(e))),
                    p("parents", e.map_new(str_(e), e.list_type(str_(e)))),
                    p("members", e.map_new(str_(e), jmembers_t(e))),
                    p("pending", e.list_new(str_(e))),
                    p("unit", e.opt_none(lt(e, "vunit"))),
                ),
            ),
            e.ret(_self_value(e, e.v("__j"))),
        ),
        exc=e.fld(e.v("zr"), "error", "type"),
    )
    maven_fns(e, x)
