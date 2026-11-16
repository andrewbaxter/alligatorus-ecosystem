"""The host side of aargvark.atz (aargvark.py's module docstring is the contract): the syntax builder's objects with
their misuse checks, and `finish`, which checks the whole syntax, derives its data types (types.py) and records per level
the facts the parser generator reads (the level's site: the flags accepted in it, what may follow it, its help)."""

from ..eco_mb import p
from ..model.gen import map_lookup
from ..target_mb import and_b, body, func_declare, or_b, ret_m, set_func, t

COUNTS = ["optional", "required", "repeated"]
SCOPES = ["inherited", "level"]
SEPS = ["comma", "space"]

# The fixed types of the derived model.
T_MODE = "aargvark_mode"
T_RESULT = "aargvark_result"
T_HELP = "aargvark_help"
T_ENTRY = "aargvark_help_entry"
T_CHILD = "aargvark_help_child"
T_SECTION = "aargvark_help_section"
T_ERROR = "aargvark_error"
T_EXPECTED = "aargvark_expected"
T_EXPECTED_VALUE = "aargvark_expected_value"
T_LINE = "aargvark_line"
T_LINE_RESULT = "aargvark_line_result"
MODES = ["run", "complete_empty", "complete_partial"]

# Each fixed type: (name, description, kind, members); a member is (name, description, ref spec), a ref spec one of
# "string", "bool", "int32", ("list", spec), ("option", spec), ("named", type name), "root" (the root level's
# struct) or None (a variant without a payload).
FIXED = [
    (
        T_MODE,
        "how to parse: to a value, or completing the token at the end (a new one, or the last one, partly typed)",
        "union",
        [("run", "", None), ("complete_empty", "", None), ("complete_partial", "", None)],
    ),
    (
        T_RESULT,
        "what a parse yields",
        "union",
        [
            ("value", "the parsed command line", "root"),
            ("help", "help was asked for", ("named", T_HELP)),
            ("complete", "the candidates for the token at the cursor", ("list", "string")),
            ("error", "the command line does not parse", ("named", T_ERROR)),
        ],
    ),
    (
        T_HELP,
        "a level's help",
        "struct",
        [
            ("usage", "", "string"),
            ("description", "", "string"),
            ("entries", "the positionals, then the flags", ("list", ("named", T_ENTRY))),
            ("children", "the subcommands", ("list", ("named", T_CHILD))),
            ("sections", "the levels below, unless they break help", ("list", ("named", T_SECTION))),
        ],
    ),
    (
        T_ENTRY,
        "a positional or flag in help",
        "struct",
        [
            ("name", "", "string"),
            ("shape", "", "string"),
            ("description", "", "string"),
            ("optional", "", "bool"),
            ("origin", "the level an inherited flag belongs to", ("option", "string")),
        ],
    ),
    (
        T_CHILD,
        "a subcommand in help",
        "struct",
        [
            ("name", "", "string"),
            ("description", "", "string"),
            ("pattern", "its positionals, or ... when it breaks help", "string"),
        ],
    ),
    (
        T_SECTION,
        "a level below the helped one, through a group or a subcommand",
        "struct",
        [
            ("name", "", "string"),
            ("pattern", "", "string"),
            ("description", "", "string"),
            ("entries", "its positionals, then its own flags", ("list", ("named", T_ENTRY))),
        ],
    ),
    (
        T_ERROR,
        "where and why a command line does not parse",
        "struct",
        [("at", "the index of the token (the token count: the end)", "int32"), ("expected", "", ("named", T_EXPECTED))],
    ),
    (
        T_EXPECTED,
        "what the parser expected",
        "union",
        [
            ("value", "a value of a positional or flag", ("named", T_EXPECTED_VALUE)),
            ("subcommand", "one of these subcommands", ("list", "string")),
            ("end", "the end of the command line", None),
            ("flag_once", "the flag at most once", "string"),
            ("flag_required", "the flag", "string"),
            ("key_once", "the key at most once", "string"),
        ],
    ),
    (
        T_EXPECTED_VALUE,
        "a node's value",
        "struct",
        [("node", "the node as help shows it", "string"), ("shape", "", "string")],
    ),
    (
        T_LINE,
        "a command line split into tokens",
        "struct",
        [("tokens", "", ("list", "string")), ("mode", "", ("named", T_MODE))],
    ),
    (
        T_LINE_RESULT,
        "a split line",
        "union",
        [("ok", "", ("named", T_LINE)), ("unterminated", "the index of the open quote", "int32")],
    ),
]

# The token syntaxes as state machines: (char class, state) -> next state, and the accepting states. The char
# classes are digit, minus, plus, dot and exp (`e` or `E`). `finish` and the generated parser run the same tables.
LEX = {
    "int": ({("digit", 0): 2, ("digit", 1): 2, ("digit", 2): 2, ("minus", 0): 1}, [2]),
    "uint": ({("digit", 0): 2, ("digit", 2): 2}, [2]),
    "float": (
        {
            ("digit", 0): 2,
            ("digit", 1): 2,
            ("digit", 2): 2,
            ("digit", 3): 4,
            ("digit", 4): 4,
            ("digit", 5): 7,
            ("digit", 6): 7,
            ("digit", 7): 7,
            ("minus", 0): 1,
            ("minus", 5): 6,
            ("plus", 5): 6,
            ("dot", 2): 3,
            ("exp", 2): 5,
            ("exp", 4): 5,
        },
        [2, 4, 7],
    ),
}
CHAR_CLASSES = {"minus": [45], "plus": [43], "dot": [46], "exp": [101, 69]}


def lex_step(e, kind, c, s, lit, true_, false_):
    """The expression of the lexer `kind`'s next state from the char code `c` and the state `s` (int expressions):
    -1 when the char cannot follow. `lit(n)` makes an int literal, `true_`/`false_` the booleans."""
    table, _ = LEX[kind]

    def chain(cls):
        out = lit(-1)
        for (cc, st), nxt in sorted(table.items(), reverse=True):
            if cc == cls:
                out = e.if_else(e.eq(s, lit(st)), lit(nxt), out)
        return out

    def is_class(cls):
        if cls == "digit":
            return e.if_else(e.mb.operator_ge(c, lit(48)), e.mb.operator_le(c, lit(57)), false_)
        out = false_
        for code in CHAR_CLASSES[cls]:
            out = e.if_else(e.eq(c, lit(code)), true_, out)
        return out

    out = lit(-1)
    for cls in ["exp", "dot", "plus", "minus", "digit"]:
        if any(cc == cls for cc, _ in table):
            out = e.if_else(is_class(cls), chain(cls), out)
    return out


def lex_accepts(e, kind, s, lit, true_, false_):
    """Whether the lexer `kind` accepts in the state `s`."""
    out = false_
    for st in LEX[kind][1]:
        out = e.if_else(e.eq(s, lit(st)), true_, out)
    return out


def _in(e, *fields):
    return e.fld(e.v("inner"), *fields)


def arg(e, *fields):
    return e.fld(e.v("arg"), *fields)


def nth(e, value, i):
    return e.mb.field(value, e.n(i))


def false(e):
    return e.mb.as_(e.b(False), e.mb.types_bool())


def true(e):
    return e.mb.as_(e.b(True), e.mb.types_bool())


def str_t(e):
    return e.mb.types_string()


def _int(e):
    return e.mb.types_int()


def key(e, value):
    return e.mb.as_(value, e.mb.types_constkey())


def _uniq(e):
    return e.call(e.eval_builtin("fresh_unique"), e.tup())


def opt_t(e, ty_):
    return e.call(e.mb.types_option(), ty_)


def opt_none(e, ty_):
    return e.call_m(opt_t(e, ty_), "none", e.tup())


def opt_some(e, ty_, value):
    return e.call_m(opt_t(e, ty_), "some", value)


def map_t(e, value_t):
    return e.map_type(e.mb.types_constkey(), value_t)


def panic(e, *parts):
    return e.mb.panic(e.cat(e.s("aargvark: "), *parts))


def method(e, out, obj, name, arg_type, ret, body_):
    """A method of `obj`; `ret` is None for one yielding nothing."""
    ret_type = e.option_type_some(ret) if ret is not None else e.option_type_none()
    out.append(e.method_impl(e.v(obj), name, arg_type, ret_type, e.stage(body_)))


def fn(e, name):
    """The set's function `name` as a value inside a body."""
    return e.lower(e.fld(e.v(name + "_b"), "func"))


def call(e, name, *args):
    """A call of the set's function `name` inside a body (one argument as it is, more as a tuple)."""
    return e.call(fn(e, name), args[0] if len(args) == 1 else e.tup(*args))


def lo_t(e, obj):
    """An object's type inside a body."""
    return e.lower(t(e, obj))


def rec_t(e, name):
    return e.fld(e.v(name + "_r"), "type")


def rec_of(e, name, *fields):
    """A value of the declared record `name` inside a body."""
    return e.mb.as_(e.rec(*fields), e.lower(rec_t(e, name)))


def union_of(e, name, tag, payload=None):
    """A value of the union `name`'s variant `tag` inside a body."""
    return e.mb.as_(
        e.call(e.lower(e.v(name + "_v_" + tag)), e.tup() if payload is None else payload),
        e.lower(e.v(name + "_t")),
    )


def ref(e, tag, value=None):
    """A value type (types.py's `vt`) made inside a body."""
    return e.call(fn(e, "vt_" + tag), e.tup() if value is None else value)


def _getters(e, out, obj, fields):
    for name, type_ in fields:
        method(e, out, obj, name, e.tup(), type_, e.seq(e.ret(_in(e, name))))


def foreach_i(e, list_, item, index, body_):
    """A statement: `body_` for each element of `list_` bound as `item`, its position as the host int `index`."""
    return e.seq(
        e.let(index + "_c", e.rec(p("v", e.int_of(0)))),
        e.foreach(
            list_,
            item,
            e.seq(e.let(index, e.fld(e.v(index + "_c"), "v")), body_, e.incr(e.fld(e.v(index + "_c"), "v"))),
        ),
    )


def flag_of(e, node, then, otherwise):
    """`then` with the flag payload of `node` bound as `__fl` when it is a flag, else `otherwise`."""
    return e.match_of(e.call_m0(node, "kind"), "__fl", otherwise, p("flag", then))


# --- declarations ---

OBJECTS = [
    ("shape", "aargvark shape"),
    ("node", "aargvark node"),
    ("level", "aargvark level"),
    ("syntax", "aargvark syntax"),
    ("site", "aargvark site"),
    ("spec", "aargvark spec"),
    ("vt", "aargvark value type"),
    ("decl", "aargvark type"),
    ("member", "aargvark member"),
]


def _union(e, top, name, variants):
    """A union `name` (`name_u`, its type `name_t`) with its constructors `name_v_<tag>`; `variants`: (tag, payload
    type expression or None)."""
    top.append(e.let(name + "_u", e.call_m0(e.v("d"), "union")))
    top.append(e.let(name + "_t", e.fld(e.v(name + "_u"), "type")))
    for tag, payload in variants:
        top.append(
            e.let(
                name + "_v_" + tag,
                e.call_m(
                    e.v(name + "_u"),
                    "variant",
                    e.rec(p("tag", e.s(tag)), p("type_ref", e.tup() if payload is None else payload)),
                ),
            )
        )


def _record(e, top, name, label, fields):
    top.append(e.let(name + "_r", e.call_m(e.v("d"), "record", e.s(label))))
    top.append(e.call_m(e.v(name + "_r"), "impl", e.rec(*[p(n, ty_) for n, ty_ in fields])))


def choice_t(e):
    """An enum choice: a structural record (what callers write)."""
    return e.rec(p("name", str_t(e)), p("doc", str_t(e)))


# The walk's maps (keyed by the id of a level: sites, structs, choices (a choice level's variant); of a node: fields,
# unions (a subcommands node's union); of a shape: enums; by a fixed type's name: named).
WALK_MAPS = ["sites", "structs", "fields", "unions", "enums", "choices", "named"]


def _walk_map_t(e, name):
    return {
        "sites": lambda: t(e, "site"),
        "structs": lambda: t(e, "decl"),
        "fields": lambda: t(e, "member"),
        "unions": lambda: t(e, "decl"),
        "enums": lambda: t(e, "decl"),
        "choices": lambda: t(e, "member"),
        "named": lambda: t(e, "decl"),
    }[name]()


def declarations(e, top):
    for name, label in OBJECTS:
        top.append(e.let(name, e.def_object(e.v("d"), label)))
    shape, level = t(e, "shape"), t(e, "level")
    _record(e, top, "int", "aargvark int", [("signed", e.mb.types_bool()), ("bits", _int(e))])
    _record(e, top, "float", "aargvark float", [("bits", _int(e))])
    _record(
        e, top, "enum", "aargvark enum", [("name", str_t(e)), ("doc", str_t(e)), ("choices", e.list_type(choice_t(e)))]
    )
    _record(e, top, "pair", "aargvark pair", [("key", shape), ("value", shape)])
    _record(e, top, "list", "aargvark list", [("elem", shape), ("sep", str_t(e))])
    _record(e, top, "group", "aargvark group", [("level", level)])
    _union(
        e,
        top,
        "shape",
        [("string", None), ("bool", None)]
        + [(tag, rec_t(e, tag)) for tag in ["int", "float", "enum", "pair", "list", "group"]],
    )
    _record(e, top, "positional", "aargvark positional", [("shape", shape)])
    _record(
        e,
        top,
        "flag",
        "aargvark flag",
        [("value", opt_t(e, shape)), ("count", str_t(e)), ("scope", str_t(e)), ("short", opt_t(e, str_t(e)))],
    )
    _record(e, top, "subcommands", "aargvark subcommands", [("choices", e.list_type(level))])
    _union(e, top, "node", [(tag, rec_t(e, tag)) for tag in ["positional", "flag", "subcommands"]])
    _record(
        e,
        top,
        "accept",
        "aargvark accept",
        [("node", t(e, "node")), ("owner", level), ("token", str_t(e)), ("short", opt_t(e, str_t(e)))],
    )
    _record(e, top, "class", "aargvark class", [("kind", str_t(e)), ("names", e.list_type(str_t(e)))])
    _record(
        e,
        top,
        "entry",
        "aargvark help entry",
        [
            ("name", str_t(e)),
            ("shape", str_t(e)),
            ("description", str_t(e)),
            ("optional", e.mb.types_bool()),
            ("origin", opt_t(e, str_t(e))),
        ],
    )
    _record(
        e, top, "child", "aargvark help child", [("name", str_t(e)), ("description", str_t(e)), ("pattern", str_t(e))]
    )
    _record(
        e,
        top,
        "section",
        "aargvark help section",
        [
            ("name", str_t(e)),
            ("pattern", str_t(e)),
            ("description", str_t(e)),
            ("entries", e.list_type(rec_t(e, "entry"))),
        ],
    )
    _record(
        e,
        top,
        "help",
        "aargvark help",
        [
            ("usage", str_t(e)),
            ("description", str_t(e)),
            ("entries", e.list_type(rec_t(e, "entry"))),
            ("children", e.list_type(rec_t(e, "child"))),
            ("sections", e.list_type(rec_t(e, "section"))),
        ],
    )
    _record(e, top, "state", "aargvark state field", [("key", str_t(e)), ("ref", t(e, "vt"))])
    _record(
        e,
        top,
        "walk",
        "aargvark walk",
        [
            ("syntax_id", e.mb.types_unique()),
            ("seen", map_t(e, level)),
            ("levels", e.list_type(level)),
            ("enum_shapes", e.list_type(shape)),
            *[(name, map_t(e, _walk_map_t(e, name))) for name in WALK_MAPS],
        ],
    )


SHAPE_FIELDS = lambda e: [("id", e.mb.types_unique()), ("view", e.v("shape_t"))]
NODE_FIELDS = lambda e: [("id", e.mb.types_unique()), ("name", str_t(e)), ("doc", str_t(e)), ("kind", e.v("node_t"))]
LEVEL_FIELDS = lambda e: [
    ("id", e.mb.types_unique()),
    ("name", str_t(e)),
    ("doc", str_t(e)),
    ("syntax_id", e.mb.types_unique()),
    ("nodes", e.list_type(t(e, "node"))),
]
SITE_FIELDS = lambda e: [
    ("level", t(e, "level")),
    ("kind", str_t(e)),
    ("words", str_t(e)),
    ("accepted", e.list_type(rec_t(e, "accept"))),
    ("follow", e.list_type(rec_t(e, "class"))),
    ("help", rec_t(e, "help")),
]
SPEC_FIELDS = lambda e: [
    ("root", t(e, "level")),
    ("decls", e.list_type(t(e, "decl"))),
    ("levels", e.list_type(t(e, "level"))),
    ("state", e.list_type(rec_t(e, "state"))),
]


def impls(e, top):
    for obj, fields in [("shape", SHAPE_FIELDS(e)), ("node", NODE_FIELDS(e)), ("site", SITE_FIELDS(e))]:
        top.append(e.object_impl(e.v(obj), e.rec(*[p(n, ty_) for n, ty_ in fields])))
        _getters(e, top, obj, fields)
    top.append(
        e.object_impl(
            e.v("level"),
            e.rec(
                *[p(n, ty_) for n, ty_ in LEVEL_FIELDS(e)],
                p("sealed", e.mb.types_bool()),
                p("broken", e.mb.types_bool()),
                p("token", str_t(e)),
            ),
        )
    )
    _getters(e, top, "level", LEVEL_FIELDS(e) + [("broken", e.mb.types_bool()), ("token", str_t(e))])
    top.append(
        e.object_impl(
            e.v("syntax"),
            e.rec(
                p("id", e.mb.types_unique()),
                p("levels", e.list_type(t(e, "level"))),
                p("finished", e.mb.types_bool()),
            ),
        )
    )
    top.append(
        e.object_impl(
            e.v("spec"),
            e.rec(
                *[p(n, ty_) for n, ty_ in SPEC_FIELDS(e)],
                *[p(name, map_t(e, _walk_map_t(e, name))) for name in WALK_MAPS],
            ),
        )
    )
    _getters(e, top, "spec", SPEC_FIELDS(e))

    def lookup(map_name, key_expr, what):
        return map_lookup(e, _in(e, map_name), key_expr, panic(e, e.s(what)))

    by_id = e.call_m0(e.v("arg"), "id")
    for mname, map_name, arg_t, key_expr, what in [
        ("site", "sites", t(e, "level"), by_id, "the level is not part of this syntax"),
        ("struct", "structs", t(e, "level"), by_id, "the level is not part of this syntax"),
        ("field", "fields", t(e, "node"), by_id, "the node is not part of this syntax"),
        ("union", "unions", t(e, "node"), by_id, "the node is not a subcommands node of this syntax"),
        ("enum", "enums", t(e, "shape"), by_id, "the shape is not an enum of this syntax"),
        ("choice", "choices", t(e, "level"), by_id, "the level is not a subcommand of this syntax"),
        ("fixed", "named", str_t(e), e.v("arg"), "no fixed type has that name"),
    ]:
        method(e, top, "spec", mname, arg_t, _walk_map_t(e, map_name), lookup(map_name, key_expr, what))
    method(
        e,
        top,
        "spec",
        "state_ref",
        t(e, "node"),
        t(e, "vt"),
        e.seq(e.ret(call(e, "state_ref", _walk_of_spec(e), e.v("arg")))),
    )
    method(
        e,
        top,
        "spec",
        "shape_ref",
        t(e, "shape"),
        t(e, "vt"),
        e.seq(e.ret(call(e, "shape_ref", _walk_of_spec(e), e.v("arg")))),
    )


def _walk_of_spec(e):
    """The walk record over a spec's maps (inside a spec method), for the functions that read them."""
    return rec_of(
        e,
        "walk",
        p("syntax_id", e.call_m0(_in(e, "root"), "syntax_id")),
        p("seen", e.map_new(e.mb.types_constkey(), lo_t(e, "level"))),
        p("levels", _in(e, "levels")),
        p("enum_shapes", e.list_new(lo_t(e, "shape"))),
        *[p(name, _in(e, name)) for name in WALK_MAPS],
    )


# --- host functions ---

FUNCS = [
    "ident",
    "dashed",
    "lex",
    "has_byte",
    "class_of",
    "class_of_node",
    "nullable",
    "name_in",
    "overlap",
    "shape_text",
    "display",
    "positionals",
    "tree",
    "tree_shape",
    "follow_after",
    "check_names",
    "check_shape",
    "collect_enums",
    "visit",
    "own_accepts",
    "entries_of",
    "pattern_of",
    "children_of",
    "sections_of",
    "help_of",
    "shape_ref",
    "field_ref",
    "state_ref",
    "decls_of",
    "state_of",
    "class_cands",
    "cands_at",
]


def declare_funcs(e, top):
    for name in FUNCS:
        func_declare(e, top, "aargvark", name)


def _func(e, top, name, arg_type, ret, body_):
    set_func(e, top, "aargvark", name, arg_type, ret, body_, declare=False)


def _bytes(e, s):
    return e.call(e.mb.eval_str_utf8(), s)


def _byte_int(e, b):
    return e.mb.as_(b, _int(e))


def _from_bytes(e, bytes_):
    return e.match_of(
        e.call(e.eval_builtin("str_from_utf8"), bytes_),
        "__s",
        None,
        p("some", e.v("__s")),
        p("none", panic(e, e.s("a name is not valid UTF-8"))),
    )


def _rng(e, c, lo_, hi):
    return and_b(e, e.mb.operator_ge(c, e.int_of(ord(lo_))), e.mb.operator_le(c, e.int_of(ord(hi))))


def _text_funcs(e, top):
    """`ident(s)`: `[a-z][a-z0-9_]*` without `__` or a trailing `_` (state keys join names with `__`); `dashed(s)`:
    `s` with `-` for `_`; `lex((kind, s))`: `s` is in the token syntax `kind` (int, uint, float: the generated parser
    runs the same machine); `has_byte((s, ch))`: `s` holds the ASCII char `ch` (a one-char string)."""
    c = e.v("__c")
    _func(
        e,
        top,
        "ident",
        str_t(e),
        e.mb.types_bool(),
        body(
            e,
            e.let("__st", e.rec(p("i", e.int_of(0)), p("under", false(e)))),
            e.foreach(
                _bytes(e, e.v("arg")),
                "__b",
                e.seq(
                    e.let("__c", _byte_int(e, e.v("__b"))),
                    e.if_else(
                        e.eq(e.fld(e.v("__st"), "i"), e.int_of(0)),
                        e.if_only(e.not_(_rng(e, c, "a", "z")), ret_m(e, false(e))),
                        e.if_else(
                            e.eq(c, e.int_of(ord("_"))),
                            e.seq(
                                e.if_only(e.fld(e.v("__st"), "under"), ret_m(e, false(e))),
                                e.mb.set(e.fld(e.v("__st"), "under"), true(e)),
                            ),
                            e.seq(
                                e.if_only(
                                    e.not_(or_b(e, _rng(e, c, "a", "z"), _rng(e, c, "0", "9"))), ret_m(e, false(e))
                                ),
                                e.mb.set(e.fld(e.v("__st"), "under"), false(e)),
                            ),
                        ),
                    ),
                    e.incr(e.fld(e.v("__st"), "i")),
                ),
            ),
            ret_m(
                e,
                and_b(e, e.mb.operator_gt(e.fld(e.v("__st"), "i"), e.int_of(0)), e.not_(e.fld(e.v("__st"), "under"))),
            ),
        ),
    )
    _func(
        e,
        top,
        "dashed",
        str_t(e),
        str_t(e),
        e.seq(
            e.let("__out", e.list_new(e.mb.types_byte())),
            e.foreach(
                _bytes(e, e.v("arg")),
                "__b",
                e.if_else(
                    e.eq(_byte_int(e, e.v("__b")), e.int_of(ord("_"))),
                    e.foreach(_bytes(e, e.s("-")), "__d", e.push(e.v("__out"), e.v("__d"))),
                    e.push(e.v("__out"), e.v("__b")),
                ),
            ),
            e.ret(_from_bytes(e, e.v("__out"))),
        ),
    )
    lit = lambda n: e.int_of(n)

    def machine(kind):
        return e.seq(
            e.let("__st", e.rec(p("v", e.int_of(0)))),
            e.foreach(
                _bytes(e, nth(e, e.v("arg"), 1)),
                "__b",
                e.seq(
                    e.let(
                        "__n",
                        lex_step(e, kind, _byte_int(e, e.v("__b")), e.fld(e.v("__st"), "v"), lit, true(e), false(e)),
                    ),
                    e.if_only(e.mb.operator_lt(e.v("__n"), e.int_of(0)), ret_m(e, false(e))),
                    e.mb.set(e.fld(e.v("__st"), "v"), e.v("__n")),
                ),
            ),
            ret_m(e, lex_accepts(e, kind, e.fld(e.v("__st"), "v"), lit, true(e), false(e))),
        )

    kind = nth(e, e.v("arg"), 0)
    _func(
        e,
        top,
        "lex",
        e.tup(str_t(e), str_t(e)),
        e.mb.types_bool(),
        body(
            e,
            *[e.if_only(e.eq(kind, e.s(k)), machine(k)) for k in LEX],
            panic(e, e.s("no token syntax "), kind),
        ),
    )
    _func(
        e,
        top,
        "has_byte",
        e.tup(str_t(e), str_t(e)),
        e.mb.types_bool(),
        body(
            e,
            e.foreach(
                _bytes(e, nth(e, e.v("arg"), 1)),
                "__w",
                e.foreach(
                    _bytes(e, nth(e, e.v("arg"), 0)),
                    "__b",
                    e.if_only(e.eq(_byte_int(e, e.v("__b")), _byte_int(e, e.v("__w"))), ret_m(e, true(e))),
                ),
            ),
            ret_m(e, false(e)),
        ),
    )


def class_new(e, kind, names=None):
    return rec_of(e, "class", p("kind", e.s(kind)), p("names", names if names is not None else e.list_new(str_t(e))))


def _names_class(e, list_, item, name_expr):
    """A `names` class over the names `name_expr` (over `item`) of the elements of `list_`."""
    return e.mb.labeled(
        "__nc",
        e.seq(
            e.let("__ns", e.list_new(str_t(e))),
            e.foreach(list_, item, e.push(e.v("__ns"), name_expr)),
            e.mb.return_to("__nc", class_new(e, "names", e.v("__ns"))),
        ),
    )


def _classes(e, top):
    """`class_of(shape)`: the tokens that can start a value of the shape; `class_of_node(node)`: a positional's (its
    shape's) or a subcommands node's (its choices' names); `nullable(node)`: a positional that may take no token (a
    space list)."""
    group_first = e.mb.labeled(
        "__gf",
        e.seq(
            e.let("__ps", call(e, "positionals", e.fld(e.v("__x"), "level"))),
            e.if_only(
                e.eq(e.fld(e.v("__ps"), "len"), e.int_of(0)),
                panic(
                    e, e.s("the group level "), e.call_m0(e.fld(e.v("__x"), "level"), "name"), e.s(" has no positional")
                ),
            ),
            e.mb.return_to("__gf", call(e, "class_of_node", e.call_m(e.v("__ps"), "get", e.int_of(0)))),
        ),
    )
    _func(
        e,
        top,
        "class_of",
        t(e, "shape"),
        rec_t(e, "class"),
        e.seq(
            e.ret(
                e.match_of(
                    e.call_m0(e.v("arg"), "view"),
                    "__x",
                    None,
                    p("string", class_new(e, "any")),
                    p("bool", class_new(e, "bool")),
                    p("int", e.if_else(e.fld(e.v("__x"), "signed"), class_new(e, "int"), class_new(e, "uint"))),
                    p("float", class_new(e, "float")),
                    p("enum", _names_class(e, e.fld(e.v("__x"), "choices"), "__ch", e.fld(e.v("__ch"), "name"))),
                    p("pair", class_new(e, "pair")),
                    p("list", call(e, "class_of", e.fld(e.v("__x"), "elem"))),
                    p("group", group_first),
                )
            )
        ),
    )
    _func(
        e,
        top,
        "class_of_node",
        t(e, "node"),
        rec_t(e, "class"),
        e.seq(
            e.ret(
                e.match_of(
                    e.call_m0(e.v("arg"), "kind"),
                    "__x",
                    None,
                    p("positional", call(e, "class_of", e.fld(e.v("__x"), "shape"))),
                    p(
                        "subcommands",
                        _names_class(e, e.fld(e.v("__x"), "choices"), "__c", e.call_m0(e.v("__c"), "token")),
                    ),
                    p("flag", panic(e, e.s("a flag has no token class"))),
                )
            )
        ),
    )
    _func(
        e,
        top,
        "nullable",
        t(e, "node"),
        e.mb.types_bool(),
        e.seq(
            e.ret(
                e.match_of(
                    e.call_m0(e.v("arg"), "kind"),
                    "__x",
                    false(e),
                    p(
                        "positional",
                        e.match_of(
                            e.call_m0(e.fld(e.v("__x"), "shape"), "view"),
                            "__s",
                            false(e),
                            p("list", e.eq(e.fld(e.v("__s"), "sep"), e.s("space"))),
                        ),
                    ),
                )
            )
        ),
    )


def _overlap(e, top):
    """`name_in((name, class))`: the token `name` is in the class; `overlap((a, b))`: some token is in both."""
    name = nth(e, e.v("arg"), 0)
    cls = nth(e, e.v("arg"), 1)
    kind = e.fld(cls, "kind")

    def lex_(k):
        return call(e, "lex", e.s(k), name)

    _func(
        e,
        top,
        "name_in",
        e.tup(str_t(e), rec_t(e, "class")),
        e.mb.types_bool(),
        body(
            e,
            e.if_only(e.eq(kind, e.s("any")), ret_m(e, true(e))),
            *[e.if_only(e.eq(kind, e.s(k)), ret_m(e, lex_(k))) for k in LEX],
            e.if_only(e.eq(kind, e.s("bool")), ret_m(e, or_b(e, e.eq(name, e.s("true")), e.eq(name, e.s("false"))))),
            e.if_only(e.eq(kind, e.s("pair")), ret_m(e, call(e, "has_byte", name, e.s("=")))),
            e.foreach(e.fld(cls, "names"), "__n", e.if_only(e.eq(e.v("__n"), name), ret_m(e, true(e)))),
            ret_m(e, false(e)),
        ),
    )
    a_, b_ = nth(e, e.v("arg"), 0), nth(e, e.v("arg"), 1)
    ak, bk = e.fld(a_, "kind"), e.fld(b_, "kind")

    def numeric(k):
        return or_b(e, or_b(e, e.eq(k, e.s("int")), e.eq(k, e.s("uint"))), e.eq(k, e.s("float")))

    def names_in(names_side, other):
        return e.foreach(
            e.fld(names_side, "names"),
            "__n",
            e.if_only(call(e, "name_in", e.v("__n"), other), ret_m(e, true(e))),
        )

    _func(
        e,
        top,
        "overlap",
        e.tup(rec_t(e, "class"), rec_t(e, "class")),
        e.mb.types_bool(),
        body(
            e,
            e.if_only(or_b(e, e.eq(ak, e.s("any")), e.eq(bk, e.s("any"))), ret_m(e, true(e))),
            e.if_only(e.eq(ak, e.s("names")), e.seq(names_in(a_, b_), ret_m(e, false(e)))),
            e.if_only(e.eq(bk, e.s("names")), e.seq(names_in(b_, a_), ret_m(e, false(e)))),
            e.if_only(and_b(e, numeric(ak), numeric(bk)), ret_m(e, true(e))),
            ret_m(e, e.eq(ak, bk)),
        ),
    )


def _texts(e, top):
    """`shape_text(shape)`: a shape as help and errors show it; `display(node)`: a node's name as they show it (a
    flag's long token `--name`, a positional's `<name>`, with `-` for `_`)."""
    st = lambda s: call(e, "shape_text", s)
    bits = lambda prefix: e.cat(e.s(prefix), e.to_str(e.fld(e.v("__x"), "bits")))
    _func(
        e,
        top,
        "shape_text",
        t(e, "shape"),
        str_t(e),
        e.seq(
            e.ret(
                e.match_of(
                    e.call_m0(e.v("arg"), "view"),
                    "__x",
                    None,
                    p("string", e.cat(e.s("<string>"))),
                    p("bool", e.cat(e.s("true|false"))),
                    p(
                        "int",
                        e.cat(e.s("<"), e.if_else(e.fld(e.v("__x"), "signed"), bits("int"), bits("uint")), e.s(">")),
                    ),
                    p("float", e.cat(e.s("<"), bits("float"), e.s(">"))),
                    p(
                        "enum",
                        e.mb.labeled(
                            "__en",
                            e.seq(
                                e.let("__ns", e.list_new(str_t(e))),
                                e.foreach(
                                    e.fld(e.v("__x"), "choices"),
                                    "__ch",
                                    e.push(e.v("__ns"), e.fld(e.v("__ch"), "name")),
                                ),
                                e.mb.return_to("__en", e.join(e.v("__ns"), "|")),
                            ),
                        ),
                    ),
                    p("pair", e.cat(st(e.fld(e.v("__x"), "key")), e.s("="), st(e.fld(e.v("__x"), "value")))),
                    p(
                        "list",
                        e.if_else(
                            e.eq(e.fld(e.v("__x"), "sep"), e.s("comma")),
                            e.cat(st(e.fld(e.v("__x"), "elem")), e.s("[,...]")),
                            e.cat(st(e.fld(e.v("__x"), "elem")), e.s(" ...")),
                        ),
                    ),
                    p(
                        "group",
                        e.cat(e.s("<"), call(e, "dashed", e.call_m0(e.fld(e.v("__x"), "level"), "name")), e.s(">")),
                    ),
                )
            )
        ),
    )
    dashed = call(e, "dashed", e.call_m0(e.v("arg"), "name"))
    _func(
        e,
        top,
        "display",
        t(e, "node"),
        str_t(e),
        e.seq(e.ret(flag_of(e, e.v("arg"), e.cat(e.s("--"), dashed), e.cat(e.s("<"), dashed, e.s(">"))))),
    )


def _positionals(e, top):
    """`positionals(level)`: its positional and subcommands nodes, in declaration order."""
    _func(
        e,
        top,
        "positionals",
        t(e, "level"),
        e.list_type(t(e, "node")),
        e.seq(
            e.let("__out", e.list_new(lo_t(e, "node"))),
            e.foreach(
                e.call_m0(e.v("arg"), "nodes"),
                "__n",
                flag_of(e, e.v("__n"), e.seq(), e.push(e.v("__out"), e.v("__n"))),
            ),
            e.ret(e.v("__out")),
        ),
    )


def _walk(e, name):
    return e.fld(nth(e, e.v("arg"), 0), name)


def _tree(e, top):
    """`tree((walk, level))` and `tree_shape((walk, shape))`: every level reachable from the root, each marked once:
    a level met twice (used in two places, or inside itself) or from another syntax is an error."""
    lv = nth(e, e.v("arg"), 1)
    _func(
        e,
        top,
        "tree",
        e.tup(rec_t(e, "walk"), t(e, "level")),
        None,
        e.seq(
            e.if_only(
                e.not_(e.eq(e.call_m0(lv, "syntax_id"), _walk(e, "syntax_id"))),
                panic(e, e.s("level "), e.call_m0(lv, "name"), e.s(" belongs to another syntax")),
            ),
            e.if_only(
                e.call_m(_walk(e, "seen"), "has", key(e, e.call_m0(lv, "id"))),
                panic(
                    e,
                    e.s("level "),
                    e.call_m0(lv, "name"),
                    e.s(" has more than one place in the syntax (each level is used once, never inside itself)"),
                ),
            ),
            e.call_m(_walk(e, "seen"), "put", e.tup(key(e, e.call_m0(lv, "id")), lv)),
            e.foreach(
                e.call_m0(lv, "nodes"),
                "__n",
                e.match_of(
                    e.call_m0(e.v("__n"), "kind"),
                    "__x",
                    None,
                    p(
                        "subcommands",
                        e.foreach(
                            e.fld(e.v("__x"), "choices"),
                            "__c",
                            call(e, "tree", nth(e, e.v("arg"), 0), e.v("__c")),
                        ),
                    ),
                    p("positional", call(e, "tree_shape", nth(e, e.v("arg"), 0), e.fld(e.v("__x"), "shape"))),
                    p(
                        "flag",
                        e.match_of(
                            e.fld(e.v("__x"), "value"),
                            "__s",
                            None,
                            p("some", call(e, "tree_shape", nth(e, e.v("arg"), 0), e.v("__s"))),
                            p("none", e.seq()),
                        ),
                    ),
                ),
            ),
        ),
    )
    sh = nth(e, e.v("arg"), 1)
    _func(
        e,
        top,
        "tree_shape",
        e.tup(rec_t(e, "walk"), t(e, "shape")),
        None,
        e.match_of(
            e.call_m0(sh, "view"),
            "__x",
            e.seq(),
            p("group", call(e, "tree", nth(e, e.v("arg"), 0), e.fld(e.v("__x"), "level"))),
            p("list", call(e, "tree_shape", nth(e, e.v("arg"), 0), e.fld(e.v("__x"), "elem"))),
            p(
                "pair",
                e.seq(
                    call(e, "tree_shape", nth(e, e.v("arg"), 0), e.fld(e.v("__x"), "key")),
                    call(e, "tree_shape", nth(e, e.v("arg"), 0), e.fld(e.v("__x"), "value")),
                ),
            ),
        ),
    )


def _follow_after(e, top):
    """`follow_after((positionals, k, kind, follow))`: the classes of what may come after the `k`th positional: the
    later positionals' up to the first that takes a token, and when all may take none, in a group level, `follow`
    (what may follow the group)."""
    a = lambda i: nth(e, e.v("arg"), i)
    _func(
        e,
        top,
        "follow_after",
        e.tup(e.list_type(t(e, "node")), _int(e), str_t(e), e.list_type(rec_t(e, "class"))),
        e.list_type(rec_t(e, "class")),
        e.seq(
            e.let("__out", e.list_new(e.lower(rec_t(e, "class")))),
            e.let("__sc", e.rec(p("v", true(e)))),
            foreach_i(
                e,
                a(0),
                "__n",
                "__j",
                e.if_only(
                    and_b(e, e.mb.operator_gt(e.v("__j"), a(1)), e.fld(e.v("__sc"), "v")),
                    e.seq(
                        e.push(e.v("__out"), call(e, "class_of_node", e.v("__n"))),
                        e.if_only(e.not_(call(e, "nullable", e.v("__n"))), e.mb.set(e.fld(e.v("__sc"), "v"), false(e))),
                    ),
                ),
            ),
            e.if_only(
                and_b(e, e.fld(e.v("__sc"), "v"), e.eq(a(2), e.s("group"))),
                e.foreach(a(3), "__f", e.push(e.v("__out"), e.v("__f"))),
            ),
            e.ret(e.v("__out")),
        ),
    )


def _where(e, lv, node):
    """`level L, node N: ` for messages."""
    return [e.s("level "), e.call_m0(lv, "name"), e.s(", node "), e.call_m0(node, "name"), e.s(": ")]


def _check_shape(e, top):
    """`check_shape((level, node, shape, ctx))`: the shape is allowed where it is (`ctx`: positional, flag,
    flag_repeated, comma (a comma list's element), space (a space list's element), pair_key, pair_value)."""
    a = lambda i: nth(e, e.v("arg"), i)
    lv, node, sh, ctx = a(0), a(1), a(2), a(3)
    where = _where(e, lv, node)

    def is_ctx(*names):
        out = None
        for n in names:
            test = e.eq(ctx, e.s(n))
            out = test if out is None else or_b(e, out, test)
        return out

    def check(shape, sub_ctx):
        return call(e, "check_shape", lv, node, shape, e.s(sub_ctx))

    def bits_check(allowed, what):
        out = None
        for b in allowed:
            test = e.eq(e.fld(e.v("__x"), "bits"), e.int_of(b))
            out = test if out is None else or_b(e, out, test)
        return e.if_only(e.not_(out), panic(e, *where, e.s(what)))

    not_key = e.if_only(is_ctx("pair_key"), panic(e, *where, e.s("a pair's key is a string, int, float or bool")))
    enum_check = e.seq(
        not_key,
        e.if_only(
            e.eq(e.fld(e.fld(e.v("__x"), "choices"), "len"), e.int_of(0)), panic(e, *where, e.s("an enum has choices"))
        ),
        e.let("__seen", e.map_new(e.mb.types_constkey(), str_t(e))),
        e.foreach(
            e.fld(e.v("__x"), "choices"),
            "__ch",
            e.seq(
                e.let("__cn", e.fld(e.v("__ch"), "name")),
                e.if_only(e.eq(e.v("__cn"), e.s("")), panic(e, *where, e.s("an enum choice has a name"))),
                e.if_only(
                    e.call_m(e.v("__seen"), "has", key(e, e.v("__cn"))),
                    panic(e, *where, e.s("the enum choice "), e.v("__cn"), e.s(" is given twice")),
                ),
                e.call_m(e.v("__seen"), "put", e.tup(key(e, e.v("__cn")), e.v("__cn"))),
                e.if_only(
                    and_b(e, is_ctx("comma"), call(e, "has_byte", e.v("__cn"), e.s(","))),
                    panic(
                        e, *where, e.s("the enum choice "), e.v("__cn"), e.s(" of a comma list's element has a comma")
                    ),
                ),
            ),
        ),
    )
    pair_check = e.seq(
        e.if_only(
            e.not_(is_ctx("flag_repeated", "comma", "space")),
            panic(e, *where, e.s("a pair is a repeated flag's value or a list's element")),
        ),
        check(e.fld(e.v("__x"), "key"), "pair_key"),
        check(e.fld(e.v("__x"), "value"), "pair_value"),
    )
    list_check = e.seq(
        e.if_only(
            e.not_(is_ctx("positional", "flag", "flag_repeated")),
            panic(e, *where, e.s("lists do not nest: a list is a positional or a flag's value")),
        ),
        e.if_else(
            e.eq(e.fld(e.v("__x"), "sep"), e.s("comma")),
            check(e.fld(e.v("__x"), "elem"), "comma"),
            e.seq(
                e.if_only(e.not_(is_ctx("positional")), panic(e, *where, e.s("a space list is a positional"))),
                check(e.fld(e.v("__x"), "elem"), "space"),
            ),
        ),
    )
    group_check = e.if_only(
        e.not_(is_ctx("positional", "space")),
        panic(e, *where, e.s("a group is a positional or a space list's element")),
    )
    _func(
        e,
        top,
        "check_shape",
        e.tup(t(e, "level"), t(e, "node"), t(e, "shape"), str_t(e)),
        None,
        e.match_of(
            e.call_m0(sh, "view"),
            "__x",
            None,
            p("string", e.seq()),
            p("bool", e.seq()),
            p("int", bits_check([8, 16, 32, 64], "an int has 8, 16, 32 or 64 bits")),
            p("float", bits_check([32, 64], "a float has 32 or 64 bits")),
            p("enum", enum_check),
            p("pair", e.seq(not_key, pair_check)),
            p(
                "list",
                e.seq(
                    not_key,
                    e.if_only(is_ctx("pair_value"), panic(e, *where, e.s("a pair's value is a scalar"))),
                    list_check,
                ),
            ),
            p(
                "group",
                e.seq(
                    not_key,
                    e.if_only(is_ctx("pair_value"), panic(e, *where, e.s("a pair's value is a scalar"))),
                    group_check,
                ),
            ),
        ),
    )


def _check_names(e, top):
    """`check_names((level, node, shape, accepted))`: no enum choice inside the shape is an accepted flag's token
    (`accepted`: a map by token) or `-h`/`--help` (it could never be given)."""
    a = lambda i: nth(e, e.v("arg"), i)
    lv, node, sh, acc = a(0), a(1), a(2), a(3)

    def sub(shape):
        return call(e, "check_names", lv, node, shape, acc)

    _func(
        e,
        top,
        "check_names",
        e.tup(t(e, "level"), t(e, "node"), t(e, "shape"), map_t(e, rec_t(e, "accept"))),
        None,
        e.match_of(
            e.call_m0(sh, "view"),
            "__x",
            e.seq(),
            p(
                "enum",
                e.foreach(
                    e.fld(e.v("__x"), "choices"),
                    "__ch",
                    e.if_only(
                        or_b(
                            e,
                            e.call_m(acc, "has", key(e, e.fld(e.v("__ch"), "name"))),
                            or_b(
                                e,
                                e.eq(e.fld(e.v("__ch"), "name"), e.s("-h")),
                                e.eq(e.fld(e.v("__ch"), "name"), e.s("--help")),
                            ),
                        ),
                        panic(
                            e,
                            *_where(e, lv, node),
                            e.s("the enum choice "),
                            e.fld(e.v("__ch"), "name"),
                            e.s(" is a flag"),
                        ),
                    ),
                ),
            ),
            p("list", sub(e.fld(e.v("__x"), "elem"))),
            p("pair", e.seq(sub(e.fld(e.v("__x"), "key")), sub(e.fld(e.v("__x"), "value")))),
        ),
    )


def _collect_enums(e, top):
    """`collect_enums((walk, shape))`: the enum shapes inside the shape, each once, onto the walk's list."""
    w = nth(e, e.v("arg"), 0)
    sh = nth(e, e.v("arg"), 1)
    _func(
        e,
        top,
        "collect_enums",
        e.tup(rec_t(e, "walk"), t(e, "shape")),
        None,
        e.match_of(
            e.call_m0(sh, "view"),
            "__x",
            e.seq(),
            p(
                "enum",
                e.seq(
                    e.let("__new", e.rec(p("v", true(e)))),
                    e.foreach(
                        e.fld(w, "enum_shapes"),
                        "__s",
                        e.if_only(
                            e.eq(e.call_m0(e.v("__s"), "id"), e.call_m0(sh, "id")),
                            e.mb.set(e.fld(e.v("__new"), "v"), false(e)),
                        ),
                    ),
                    e.if_only(e.fld(e.v("__new"), "v"), e.push(e.fld(w, "enum_shapes"), sh)),
                ),
            ),
            p("list", call(e, "collect_enums", w, e.fld(e.v("__x"), "elem"))),
            p(
                "pair",
                e.seq(
                    call(e, "collect_enums", w, e.fld(e.v("__x"), "key")),
                    call(e, "collect_enums", w, e.fld(e.v("__x"), "value")),
                ),
            ),
        ),
    )


def _visit(e, top):
    """`visit((walk, level, kind, words, inherited, follow))`: the level checked at its site (kind root, subcommand
    or group; `words` the command words reaching it; `inherited` the flags of its ancestors accepted in it; `follow`
    the classes of what may follow it, for a group), its site recorded, then its children visited."""
    a = lambda i: nth(e, e.v("arg"), i)
    w, lv, kind, words, inherited, follow = (a(i) for i in range(6))
    name = e.call_m0(lv, "name")
    accept_t = e.lower(rec_t(e, "accept"))
    reserved = e.foreach(
        e.call_m0(lv, "nodes"),
        "__n",
        flag_of(
            e,
            e.v("__n"),
            e.seq(
                e.if_only(
                    e.eq(e.call_m0(e.v("__n"), "name"), e.s("help")),
                    panic(e, e.s("level "), name, e.s(": help is the reserved flag --help")),
                ),
                e.match_of(
                    e.fld(e.v("__fl"), "short"),
                    "__sh",
                    None,
                    p(
                        "some",
                        e.if_only(
                            e.eq(e.v("__sh"), e.s("h")),
                            panic(e, e.s("level "), name, e.s(": -h is the reserved help flag")),
                        ),
                    ),
                    p("none", e.seq()),
                ),
            ),
            e.seq(),
        ),
    )

    def seen_token(tok_expr):
        return e.seq(
            e.if_only(
                e.call_m(e.v("__seen"), "has", key(e, tok_expr)),
                e.seq(
                    e.let("__other", e.call_m(e.v("__seen"), "get", key(e, tok_expr))),
                    panic(
                        e,
                        e.s("level "),
                        name,
                        e.s(": the flag "),
                        tok_expr,
                        e.s(" of level "),
                        e.call_m0(e.fld(e.v("__a"), "owner"), "name"),
                        e.s(" and the flag "),
                        e.fld(e.v("__other"), "token"),
                        e.s(" of level "),
                        e.call_m0(e.fld(e.v("__other"), "owner"), "name"),
                        e.s(" are both accepted here"),
                    ),
                ),
            ),
            e.call_m(e.v("__seen"), "put", e.tup(key(e, tok_expr), e.v("__a"))),
        )

    shapes = e.foreach(
        e.call_m0(lv, "nodes"),
        "__n",
        e.match_of(
            e.call_m0(e.v("__n"), "kind"),
            "__x",
            None,
            p(
                "positional",
                e.seq(
                    call(e, "check_shape", lv, e.v("__n"), e.fld(e.v("__x"), "shape"), e.s("positional")),
                    call(e, "check_names", lv, e.v("__n"), e.fld(e.v("__x"), "shape"), e.v("__seen")),
                    call(e, "collect_enums", w, e.fld(e.v("__x"), "shape")),
                ),
            ),
            p(
                "flag",
                e.match_of(
                    e.fld(e.v("__x"), "value"),
                    "__s",
                    None,
                    p(
                        "none",
                        e.if_only(
                            e.not_(e.eq(e.fld(e.v("__x"), "count"), e.s("optional"))),
                            panic(e, *_where(e, lv, e.v("__n")), e.s("a flag without a value is optional")),
                        ),
                    ),
                    p(
                        "some",
                        e.seq(
                            call(
                                e,
                                "check_shape",
                                lv,
                                e.v("__n"),
                                e.v("__s"),
                                e.if_else(
                                    e.eq(e.fld(e.v("__x"), "count"), e.s("repeated")),
                                    e.dstr("flag_repeated"),
                                    e.dstr("flag"),
                                ),
                            ),
                            call(e, "check_names", lv, e.v("__n"), e.v("__s"), e.v("__seen")),
                            call(e, "collect_enums", w, e.v("__s")),
                        ),
                    ),
                ),
            ),
            p(
                "subcommands",
                e.seq(
                    e.if_only(
                        e.eq(e.fld(e.fld(e.v("__x"), "choices"), "len"), e.int_of(0)),
                        panic(e, *_where(e, lv, e.v("__n")), e.s("subcommands have choices")),
                    ),
                    e.if_only(
                        e.eq(kind, e.s("group")),
                        panic(e, *_where(e, lv, e.v("__n")), e.s("a group level has no subcommands")),
                    ),
                    e.let("__toks", e.map_new(e.mb.types_constkey(), str_t(e))),
                    e.foreach(
                        e.fld(e.v("__x"), "choices"),
                        "__c",
                        e.seq(
                            e.let("__ct", e.call_m0(e.v("__c"), "token")),
                            e.if_only(
                                or_b(
                                    e,
                                    e.call_m(e.v("__toks"), "has", key(e, e.v("__ct"))),
                                    or_b(
                                        e,
                                        e.call_m(e.v("__seen"), "has", key(e, e.v("__ct"))),
                                        or_b(e, e.eq(e.v("__ct"), e.s("-h")), e.eq(e.v("__ct"), e.s("--help"))),
                                    ),
                                ),
                                panic(
                                    e,
                                    *_where(e, lv, e.v("__n")),
                                    e.s("the subcommand token "),
                                    e.v("__ct"),
                                    e.s(" is given twice or is a flag"),
                                ),
                            ),
                            e.call_m(e.v("__toks"), "put", e.tup(key(e, e.v("__ct")), e.v("__ct"))),
                        ),
                    ),
                ),
            ),
        ),
    )
    placement = foreach_i(
        e,
        e.v("__ps"),
        "__n",
        "__j",
        e.match_of(
            e.call_m0(e.v("__n"), "kind"),
            "__x",
            e.seq(),
            p(
                "subcommands",
                e.if_only(
                    e.not_(e.eq(e.v("__j"), e.mb.operator_sub(e.fld(e.v("__ps"), "len"), e.int_of(1)))),
                    panic(e, *_where(e, lv, e.v("__n")), e.s("subcommands are the level's last positional")),
                ),
            ),
        ),
    )
    group_rules = e.if_only(
        e.eq(kind, e.s("group")),
        e.seq(
            e.if_only(
                e.eq(e.fld(e.v("__ps"), "len"), e.int_of(0)),
                panic(e, e.s("the group level "), name, e.s(" has no positional")),
            ),
            e.if_only(
                call(e, "nullable", e.call_m(e.v("__ps"), "get", e.int_of(0))),
                panic(e, e.s("the group level "), name, e.s("'s first positional takes one token, not a space list")),
            ),
        ),
    )
    spaces = foreach_i(
        e,
        e.v("__ps"),
        "__n",
        "__j",
        e.if_only(
            call(e, "nullable", e.v("__n")),
            e.seq(
                e.let("__ec", call(e, "class_of_node", e.v("__n"))),
                e.foreach(
                    call(e, "follow_after", e.v("__ps"), e.v("__j"), kind, follow),
                    "__fc",
                    e.if_only(
                        call(e, "overlap", e.v("__ec"), e.v("__fc")),
                        panic(
                            e,
                            *_where(e, lv, e.v("__n")),
                            e.s("the space list's elements could be read as what follows it"),
                        ),
                    ),
                ),
            ),
        ),
    )
    inherit_only = e.foreach(
        e.v("__acc"),
        "__a",
        flag_of(
            e,
            e.fld(e.v("__a"), "node"),
            e.if_only(e.eq(e.fld(e.v("__fl"), "scope"), e.s("inherited")), e.push(e.v("__inh"), e.v("__a"))),
            e.seq(),
        ),
    )
    no_follow = e.list_new(e.lower(rec_t(e, "class")))
    children = foreach_i(
        e,
        e.v("__ps"),
        "__n",
        "__j",
        e.match_of(
            e.call_m0(e.v("__n"), "kind"),
            "__x",
            None,
            p(
                "subcommands",
                e.foreach(
                    e.fld(e.v("__x"), "choices"),
                    "__c",
                    call(
                        e,
                        "visit",
                        w,
                        e.v("__c"),
                        e.s("subcommand"),
                        e.cat(words, e.s(" "), e.call_m0(e.v("__c"), "token")),
                        e.v("__inh"),
                        no_follow,
                    ),
                ),
            ),
            p(
                "positional",
                e.match_of(
                    e.call_m0(e.fld(e.v("__x"), "shape"), "view"),
                    "__s",
                    e.seq(),
                    p(
                        "group",
                        call(
                            e,
                            "visit",
                            w,
                            e.fld(e.v("__s"), "level"),
                            e.s("group"),
                            words,
                            e.v("__acc"),
                            call(e, "follow_after", e.v("__ps"), e.v("__j"), kind, follow),
                        ),
                    ),
                    p(
                        "list",
                        e.match_of(
                            e.call_m0(e.fld(e.v("__s"), "elem"), "view"),
                            "__g",
                            e.seq(),
                            p(
                                "group",
                                e.seq(
                                    e.let("__gfo", e.list_new(e.lower(rec_t(e, "class")))),
                                    e.push(e.v("__gfo"), call(e, "class_of", e.fld(e.v("__s"), "elem"))),
                                    e.foreach(
                                        call(e, "follow_after", e.v("__ps"), e.v("__j"), kind, follow),
                                        "__fc",
                                        e.push(e.v("__gfo"), e.v("__fc")),
                                    ),
                                    call(
                                        e,
                                        "visit",
                                        w,
                                        e.fld(e.v("__g"), "level"),
                                        e.s("group"),
                                        words,
                                        e.v("__acc"),
                                        e.v("__gfo"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            p("flag", e.seq()),
        ),
    )
    _func(
        e,
        top,
        "visit",
        e.tup(
            rec_t(e, "walk"),
            t(e, "level"),
            str_t(e),
            str_t(e),
            e.list_type(rec_t(e, "accept")),
            e.list_type(rec_t(e, "class")),
        ),
        None,
        e.seq(
            reserved,
            e.let("__acc", call(e, "own_accepts", lv)),
            e.foreach(inherited, "__i", e.push(e.v("__acc"), e.v("__i"))),
            e.let("__seen", e.map_new(e.mb.types_constkey(), accept_t)),
            e.foreach(
                e.v("__acc"),
                "__a",
                e.seq(
                    seen_token(e.fld(e.v("__a"), "token")),
                    e.match_of(
                        e.fld(e.v("__a"), "short"), "__sh", None, p("some", seen_token(e.v("__sh"))), p("none", e.seq())
                    ),
                ),
            ),
            e.let("__ps", call(e, "positionals", lv)),
            placement,
            group_rules,
            shapes,
            spaces,
            e.let(
                "__site",
                e.call(
                    e.lower(e.fld(e.v("site"), "new")),
                    e.rec(
                        p("level", lv),
                        p("kind", kind),
                        p("words", words),
                        p("accepted", e.v("__acc")),
                        p("follow", follow),
                        p("help", call(e, "help_of", lv, words, e.v("__acc"), e.v("__ps"))),
                    ),
                ),
            ),
            e.call_m(e.fld(w, "sites"), "put", e.tup(key(e, e.call_m0(lv, "id")), e.v("__site"))),
            e.push(e.fld(w, "levels"), lv),
            e.let("__inh", e.list_new(accept_t)),
            inherit_only,
            children,
        ),
    )


def _help_of(e, top):
    """The help pieces: `own_accepts(level)` (its own flags as accepted entries); `entries_of((level, accepted,
    positionals))` (an entry per positional, then per accepted flag, an ancestor's marked with its level's name);
    `pattern_of((positionals, flags))` (the positionals' placeholders, `[flags]` when there are flags);
    `children_of(positionals)` (the subcommands, each with its pattern, `...` for a level that breaks help);
    `sections_of((level, out))` (onto `out`, a section per level below the level through its groups and
    subcommands, depth first, a level that breaks help left out with everything below it); `help_of((level, words,
    accepted, positionals))` (the level's help: the usage line (the words, then the pattern), the description, the
    entries, the children and the sections)."""
    a = lambda i: nth(e, e.v("arg"), i)
    entry = lambda *fields: rec_of(e, "entry", *fields)
    lv = a(0)
    _func(
        e,
        top,
        "own_accepts",
        t(e, "level"),
        e.list_type(rec_t(e, "accept")),
        e.seq(
            e.let("__out", e.list_new(e.lower(rec_t(e, "accept")))),
            e.foreach(
                e.call_m0(e.v("arg"), "nodes"),
                "__n",
                flag_of(
                    e,
                    e.v("__n"),
                    e.push(
                        e.v("__out"),
                        rec_of(
                            e,
                            "accept",
                            p("node", e.v("__n")),
                            p("owner", e.v("arg")),
                            p("token", e.cat(e.s("--"), call(e, "dashed", e.call_m0(e.v("__n"), "name")))),
                            p(
                                "short",
                                e.match_of(
                                    e.fld(e.v("__fl"), "short"),
                                    "__sh",
                                    None,
                                    p("some", opt_some(e, str_t(e), e.cat(e.s("-"), e.v("__sh")))),
                                    p("none", opt_none(e, str_t(e))),
                                ),
                            ),
                        ),
                    ),
                    e.seq(),
                ),
            ),
            e.ret(e.v("__out")),
        ),
    )
    positional_entries = e.foreach(
        a(2),
        "__n",
        e.push(
            e.v("__ents"),
            entry(
                p("name", call(e, "display", e.v("__n"))),
                p(
                    "shape",
                    e.match_of(
                        e.call_m0(e.v("__n"), "kind"),
                        "__x",
                        None,
                        p("positional", call(e, "shape_text", e.fld(e.v("__x"), "shape"))),
                        p(
                            "subcommands",
                            e.mb.labeled(
                                "__sn",
                                e.seq(
                                    e.let("__ns", e.list_new(str_t(e))),
                                    e.foreach(
                                        e.fld(e.v("__x"), "choices"),
                                        "__c",
                                        e.push(e.v("__ns"), e.call_m0(e.v("__c"), "token")),
                                    ),
                                    e.mb.return_to("__sn", e.join(e.v("__ns"), "|")),
                                ),
                            ),
                        ),
                        p("flag", panic(e, e.s("a flag is not a positional"))),
                    ),
                ),
                p("description", e.call_m0(e.v("__n"), "doc")),
                p("optional", call(e, "nullable", e.v("__n"))),
                p("origin", opt_none(e, str_t(e))),
            ),
        ),
    )
    flag_entries = e.foreach(
        a(1),
        "__a",
        flag_of(
            e,
            e.fld(e.v("__a"), "node"),
            e.push(
                e.v("__ents"),
                entry(
                    p(
                        "name",
                        e.match_of(
                            e.fld(e.v("__a"), "short"),
                            "__sh",
                            None,
                            p("some", e.cat(e.v("__sh"), e.s(", "), e.fld(e.v("__a"), "token"))),
                            p("none", e.cat(e.fld(e.v("__a"), "token"))),
                        ),
                    ),
                    p(
                        "shape",
                        e.match_of(
                            e.fld(e.v("__fl"), "value"),
                            "__s",
                            None,
                            p("some", call(e, "shape_text", e.v("__s"))),
                            p("none", e.cat(e.s(""))),
                        ),
                    ),
                    p("description", e.call_m0(e.fld(e.v("__a"), "node"), "doc")),
                    p("optional", e.not_(e.eq(e.fld(e.v("__fl"), "count"), e.s("required")))),
                    p(
                        "origin",
                        e.if_else(
                            e.eq(e.call_m0(e.fld(e.v("__a"), "owner"), "id"), e.call_m0(lv, "id")),
                            opt_none(e, str_t(e)),
                            opt_some(e, str_t(e), e.call_m0(e.fld(e.v("__a"), "owner"), "name")),
                        ),
                    ),
                ),
            ),
            panic(e, e.s("an accepted node is a flag")),
        ),
    )
    _func(
        e,
        top,
        "entries_of",
        e.tup(t(e, "level"), e.list_type(rec_t(e, "accept")), e.list_type(t(e, "node"))),
        e.list_type(rec_t(e, "entry")),
        e.seq(
            e.let("__ents", e.list_new(e.lower(rec_t(e, "entry")))),
            positional_entries,
            flag_entries,
            e.ret(e.v("__ents")),
        ),
    )
    _func(
        e,
        top,
        "pattern_of",
        e.tup(e.list_type(t(e, "node")), e.mb.types_bool()),
        str_t(e),
        e.seq(
            e.let("__use", e.list_new(str_t(e))),
            e.foreach(
                a(0),
                "__n",
                e.push(
                    e.v("__use"),
                    e.if_else(
                        call(e, "nullable", e.v("__n")),
                        e.cat(call(e, "display", e.v("__n")), e.s("...")),
                        call(e, "display", e.v("__n")),
                    ),
                ),
            ),
            e.if_only(a(1), e.push(e.v("__use"), e.s("[flags]"))),
            e.ret(e.join(e.v("__use"), " ")),
        ),
    )

    def level_pattern(level_expr):
        return call(
            e,
            "pattern_of",
            call(e, "positionals", level_expr),
            e.not_(e.eq(e.fld(call(e, "own_accepts", level_expr), "len"), e.int_of(0))),
        )

    _func(
        e,
        top,
        "children_of",
        e.list_type(t(e, "node")),
        e.list_type(rec_t(e, "child")),
        e.seq(
            e.let("__kids", e.list_new(e.lower(rec_t(e, "child")))),
            e.foreach(
                e.v("arg"),
                "__n",
                e.match_of(
                    e.call_m0(e.v("__n"), "kind"),
                    "__x",
                    e.seq(),
                    p(
                        "subcommands",
                        e.foreach(
                            e.fld(e.v("__x"), "choices"),
                            "__c",
                            e.push(
                                e.v("__kids"),
                                rec_of(
                                    e,
                                    "child",
                                    p("name", e.call_m0(e.v("__c"), "token")),
                                    p("description", e.call_m0(e.v("__c"), "doc")),
                                    p(
                                        "pattern",
                                        e.if_else(
                                            e.call_m0(e.v("__c"), "broken"), e.dstr("..."), level_pattern(e.v("__c"))
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(e.v("__kids")),
        ),
    )
    out = a(1)
    below = lambda level_expr: e.seq(
        e.let("__bl", level_expr),
        e.if_only(
            e.not_(e.call_m0(e.v("__bl"), "broken")),
            e.seq(
                e.push(
                    out,
                    rec_of(
                        e,
                        "section",
                        p("name", e.call_m0(e.v("__bl"), "name")),
                        p("pattern", level_pattern(e.v("__bl"))),
                        p("description", e.call_m0(e.v("__bl"), "doc")),
                        p(
                            "entries",
                            call(
                                e,
                                "entries_of",
                                e.v("__bl"),
                                call(e, "own_accepts", e.v("__bl")),
                                call(e, "positionals", e.v("__bl")),
                            ),
                        ),
                    ),
                ),
                call(e, "sections_of", e.v("__bl"), out),
            ),
        ),
    )
    _func(
        e,
        top,
        "sections_of",
        e.tup(t(e, "level"), e.list_type(rec_t(e, "section"))),
        None,
        e.foreach(
            call(e, "positionals", lv),
            "__n",
            e.match_of(
                e.call_m0(e.v("__n"), "kind"),
                "__x",
                e.seq(),
                p("subcommands", e.foreach(e.fld(e.v("__x"), "choices"), "__c", below(e.v("__c")))),
                p(
                    "positional",
                    e.match_of(
                        e.call_m0(e.fld(e.v("__x"), "shape"), "view"),
                        "__sv",
                        e.seq(),
                        p("group", below(e.fld(e.v("__sv"), "level"))),
                        p(
                            "list",
                            e.match_of(
                                e.call_m0(e.fld(e.v("__sv"), "elem"), "view"),
                                "__ev",
                                e.seq(),
                                p("group", below(e.fld(e.v("__ev"), "level"))),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    words, acc, ps = a(1), a(2), a(3)
    pattern = call(e, "pattern_of", ps, e.not_(e.eq(e.fld(acc, "len"), e.int_of(0))))
    _func(
        e,
        top,
        "help_of",
        e.tup(t(e, "level"), str_t(e), e.list_type(rec_t(e, "accept")), e.list_type(t(e, "node"))),
        rec_t(e, "help"),
        e.seq(
            e.let("__secs", e.list_new(e.lower(rec_t(e, "section")))),
            call(e, "sections_of", lv, e.v("__secs")),
            e.let("__pat", pattern),
            e.ret(
                rec_of(
                    e,
                    "help",
                    p(
                        "usage",
                        e.if_else(e.eq(e.v("__pat"), e.s("")), e.cat(words), e.cat(words, e.s(" "), e.v("__pat"))),
                    ),
                    p("description", e.call_m0(lv, "doc")),
                    p("entries", call(e, "entries_of", lv, acc, ps)),
                    p("children", call(e, "children_of", ps)),
                    p("sections", e.v("__secs")),
                )
            ),
        ),
    )


def _refs(e, top):
    """`shape_ref((walk, shape))`: the value type (`vt`, types.py) of a shape's value (a list of pairs is a map);
    `field_ref((walk, node))`: of a node's field (a value-less flag a bool, an optional flag an option, a repeated
    one a list or a map, subcommands their union); `state_ref((walk, node))`: of its parse state (an option of the
    field while it may be unset: a positional taking a token, subcommands, a required flag)."""
    w = nth(e, e.v("arg"), 0)
    x1 = nth(e, e.v("arg"), 1)

    def sr(shape):
        return call(e, "shape_ref", w, shape)

    def named(map_name, id_expr):
        return ref(e, "named", e.call_m(e.fld(w, map_name), "get", key(e, id_expr)))

    def list_or_map(elem_shape):
        return e.match_of(
            e.call_m0(elem_shape, "view"),
            "__pp",
            ref(e, "list", sr(elem_shape)),
            p("pair", ref(e, "map", e.tup(sr(e.fld(e.v("__pp"), "key")), sr(e.fld(e.v("__pp"), "value"))))),
        )

    _func(
        e,
        top,
        "shape_ref",
        e.tup(rec_t(e, "walk"), t(e, "shape")),
        t(e, "vt"),
        e.seq(
            e.ret(
                e.match_of(
                    e.call_m0(x1, "view"),
                    "__x",
                    None,
                    p("string", ref(e, "string")),
                    p("bool", ref(e, "bool")),
                    p(
                        "int",
                        ref(
                            e,
                            "int",
                            e.rec(p("signed", e.fld(e.v("__x"), "signed")), p("bits", e.fld(e.v("__x"), "bits"))),
                        ),
                    ),
                    p("float", ref(e, "float", e.rec(p("bits", e.fld(e.v("__x"), "bits"))))),
                    p("enum", named("enums", e.call_m0(x1, "id"))),
                    p("group", named("structs", e.call_m0(e.fld(e.v("__x"), "level"), "id"))),
                    p("list", list_or_map(e.fld(e.v("__x"), "elem"))),
                    p("pair", panic(e, e.s("a pair has no value of its own"))),
                )
            )
        ),
    )
    _func(
        e,
        top,
        "field_ref",
        e.tup(rec_t(e, "walk"), t(e, "node")),
        t(e, "vt"),
        e.seq(
            e.ret(
                e.match_of(
                    e.call_m0(x1, "kind"),
                    "__x",
                    None,
                    p("positional", sr(e.fld(e.v("__x"), "shape"))),
                    p("subcommands", named("unions", e.call_m0(x1, "id"))),
                    p(
                        "flag",
                        e.match_of(
                            e.fld(e.v("__x"), "value"),
                            "__s",
                            None,
                            p("none", ref(e, "bool")),
                            p(
                                "some",
                                e.if_else(
                                    e.eq(e.fld(e.v("__x"), "count"), e.s("optional")),
                                    ref(e, "option", sr(e.v("__s"))),
                                    e.if_else(
                                        e.eq(e.fld(e.v("__x"), "count"), e.s("required")),
                                        sr(e.v("__s")),
                                        list_or_map(e.v("__s")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                )
            )
        ),
    )
    unset = e.match_of(
        e.call_m0(x1, "kind"),
        "__x",
        None,
        p("positional", e.not_(call(e, "nullable", x1))),
        p("subcommands", true(e)),
        p("flag", e.eq(e.fld(e.v("__x"), "count"), e.s("required"))),
    )
    _func(
        e,
        top,
        "state_ref",
        e.tup(rec_t(e, "walk"), t(e, "node")),
        t(e, "vt"),
        e.seq(
            e.let("__fr", call(e, "field_ref", w, x1)),
            e.ret(e.if_else(unset, ref(e, "option", e.v("__fr")), e.v("__fr"))),
        ),
    )


def state_key_pos(e, level_name):
    return e.cat(e.s("pos__"), level_name)


def state_key_node(e, level_name, node_name):
    return e.cat(e.s("val__"), level_name, e.s("__"), node_name)


# The parse state's bookkeeping fields: (key, ref spec as in FIXED).
BOOKKEEPING = [("i", "int32"), ("cur", "int32"), ("end", "int32")]


def fixed_ref(e, spec, handles, root_ref=None):
    """A host expression of the value type (`vt`) of a FIXED ref spec; `handles(name)` the handle of a fixed type."""
    if spec == "string":
        return ref(e, "string")
    if spec == "bool":
        return ref(e, "bool")
    if spec == "int32":
        return ref(e, "int", e.rec(p("signed", true(e)), p("bits", e.int_of(32))))
    if spec == "root":
        return root_ref
    kind, inner = spec
    if kind == "named":
        return ref(e, "named", handles(inner))
    return ref(e, kind, fixed_ref(e, inner, handles, root_ref))


def _decls_of(e, top):
    """`decls_of(walk)`: the types the syntax yields (types.py): a struct per level (a field per node), a union per
    subcommands node (a variant per choice level, named by it, its struct the payload), an enum per enum shape, and
    the fixed types; the walk's maps filled with them and with the fields and variants."""
    w = e.v("arg")

    def put(map_name, id_expr, value):
        return e.call_m(e.fld(w, map_name), "put", e.tup(key(e, id_expr), value))

    def declare(name_expr, doc_expr, kind):
        """Statements (spliced into the enclosing sequence: a `let` is scoped to its sequence) binding `__dn`."""
        return [
            e.let("__dn", call(e, "decl_new", e.rec(p("name", name_expr), p("doc", doc_expr), p("kind", e.s(kind))))),
            e.push(e.v("__out"), e.v("__dn")),
        ]

    def fixed(name):
        return e.call_m(e.fld(w, "named"), "get", key(e, e.s(name)))

    def member(decl_expr, name_expr, doc_expr, payload):
        return e.call_m(decl_expr, "member", e.rec(p("name", name_expr), p("doc", doc_expr), p("payload", payload)))

    vt_opt = opt_t(e, lo_t(e, "vt"))
    none = e.call_m(vt_opt, "none", e.tup())
    root_ref = ref(
        e,
        "named",
        e.call_m(e.fld(w, "structs"), "get", key(e, e.call_m0(e.call_m(e.fld(w, "levels"), "get", e.int_of(0)), "id"))),
    )
    fixed_members = []
    for name, desc, kind, members in FIXED:
        for mname, mdesc, spec in members:
            payload = none if spec is None else e.call_m(vt_opt, "some", fixed_ref(e, spec, fixed, root_ref))
            fixed_members.append(member(fixed(name), e.s(mname), e.s(mdesc), payload))
    _func(
        e,
        top,
        "decls_of",
        rec_t(e, "walk"),
        e.list_type(t(e, "decl")),
        e.seq(
            e.let("__out", e.list_new(lo_t(e, "decl"))),
            e.foreach(
                e.fld(w, "levels"),
                "__l",
                e.seq(
                    *declare(e.call_m0(e.v("__l"), "name"), e.call_m0(e.v("__l"), "doc"), "struct"),
                    put("structs", e.call_m0(e.v("__l"), "id"), e.v("__dn")),
                ),
            ),
            e.foreach(
                e.fld(w, "levels"),
                "__l",
                e.foreach(
                    e.call_m0(e.v("__l"), "nodes"),
                    "__n",
                    e.match_of(
                        e.call_m0(e.v("__n"), "kind"),
                        "__x",
                        e.seq(),
                        p(
                            "subcommands",
                            e.seq(
                                *declare(
                                    e.cat(e.call_m0(e.v("__l"), "name"), e.s("_"), e.call_m0(e.v("__n"), "name")),
                                    e.call_m0(e.v("__n"), "doc"),
                                    "union",
                                ),
                                put("unions", e.call_m0(e.v("__n"), "id"), e.v("__dn")),
                            ),
                        ),
                    ),
                ),
            ),
            e.foreach(
                e.fld(w, "enum_shapes"),
                "__s",
                e.match_of(
                    e.call_m0(e.v("__s"), "view"),
                    "__x",
                    e.seq(),
                    p(
                        "enum",
                        e.seq(
                            *declare(e.fld(e.v("__x"), "name"), e.fld(e.v("__x"), "doc"), "enum"),
                            put("enums", e.call_m0(e.v("__s"), "id"), e.v("__dn")),
                        ),
                    ),
                ),
            ),
            *[
                e.seq(*declare(e.s(name), e.s(desc), kind), put("named", e.s(name), e.v("__dn")))
                for name, desc, kind, _ in FIXED
            ],
            e.foreach(
                e.fld(w, "levels"),
                "__l",
                e.seq(
                    e.let("__h", e.call_m(e.fld(w, "structs"), "get", key(e, e.call_m0(e.v("__l"), "id")))),
                    e.foreach(
                        e.call_m0(e.v("__l"), "nodes"),
                        "__n",
                        put(
                            "fields",
                            e.call_m0(e.v("__n"), "id"),
                            member(
                                e.v("__h"),
                                e.call_m0(e.v("__n"), "name"),
                                e.call_m0(e.v("__n"), "doc"),
                                e.call_m(vt_opt, "some", call(e, "field_ref", w, e.v("__n"))),
                            ),
                        ),
                    ),
                ),
            ),
            e.foreach(
                e.fld(w, "levels"),
                "__l",
                e.foreach(
                    e.call_m0(e.v("__l"), "nodes"),
                    "__n",
                    e.match_of(
                        e.call_m0(e.v("__n"), "kind"),
                        "__x",
                        e.seq(),
                        p(
                            "subcommands",
                            e.seq(
                                e.let("__u", e.call_m(e.fld(w, "unions"), "get", key(e, e.call_m0(e.v("__n"), "id")))),
                                e.foreach(
                                    e.fld(e.v("__x"), "choices"),
                                    "__c",
                                    put(
                                        "choices",
                                        e.call_m0(e.v("__c"), "id"),
                                        member(
                                            e.v("__u"),
                                            e.call_m0(e.v("__c"), "name"),
                                            e.call_m0(e.v("__c"), "doc"),
                                            e.call_m(
                                                vt_opt,
                                                "some",
                                                ref(
                                                    e,
                                                    "named",
                                                    e.call_m(
                                                        e.fld(w, "structs"), "get", key(e, e.call_m0(e.v("__c"), "id"))
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.foreach(
                e.fld(w, "enum_shapes"),
                "__s",
                e.match_of(
                    e.call_m0(e.v("__s"), "view"),
                    "__x",
                    e.seq(),
                    p(
                        "enum",
                        e.seq(
                            e.let("__h", e.call_m(e.fld(w, "enums"), "get", key(e, e.call_m0(e.v("__s"), "id")))),
                            e.foreach(
                                e.fld(e.v("__x"), "choices"),
                                "__ch",
                                member(e.v("__h"), e.fld(e.v("__ch"), "name"), e.fld(e.v("__ch"), "doc"), none),
                            ),
                        ),
                    ),
                ),
            ),
            *fixed_members,
            e.ret(e.v("__out")),
        ),
    )


def _state_of(e, top):
    """`state_of(walk)`: the parse state's fields (after `model_of`): the bookkeeping (the tokens, the index of the
    next token `i`, the cursor's index `cur` (-1 when not completing), the `end` of the tokens parsed, the cursor
    token's `prefix`), each level's next positional `pos__<level>` and each node's `val__<level>__<node>`."""
    w = e.v("arg")

    def state(key_expr, ref_expr):
        return e.push(e.v("__out"), rec_of(e, "state", p("key", key_expr), p("ref", ref_expr)))

    no_handles = lambda name: None
    _func(
        e,
        top,
        "state_of",
        rec_t(e, "walk"),
        e.list_type(rec_t(e, "state")),
        e.seq(
            e.let("__out", e.list_new(e.lower(rec_t(e, "state")))),
            *[state(e.s(k), fixed_ref(e, spec, no_handles)) for k, spec in BOOKKEEPING],
            e.foreach(
                e.fld(w, "levels"),
                "__l",
                e.seq(
                    state(state_key_pos(e, e.call_m0(e.v("__l"), "name")), fixed_ref(e, "int32", no_handles)),
                    e.foreach(
                        e.call_m0(e.v("__l"), "nodes"),
                        "__n",
                        state(
                            state_key_node(e, e.call_m0(e.v("__l"), "name"), e.call_m0(e.v("__n"), "name")),
                            call(e, "state_ref", w, e.v("__n")),
                        ),
                    ),
                ),
            ),
            e.ret(e.v("__out")),
        ),
    )


def _cands(e, top):
    """`class_cands(class)`: the tokens completion offers for a class (its names, or `true`/`false`; none for the
    open classes); `cands_at((site, k))`: the candidates when the cursor is at the level's `k`th positional (the
    positional count: past them): the value candidates of what may come there, then the accepted flags' tokens."""
    cls = e.v("arg")
    _func(
        e,
        top,
        "class_cands",
        rec_t(e, "class"),
        e.list_type(str_t(e)),
        e.seq(
            e.let("__out", e.list_new(str_t(e))),
            e.if_only(
                e.eq(e.fld(cls, "kind"), e.s("bool")),
                e.seq(e.push(e.v("__out"), e.s("true")), e.push(e.v("__out"), e.s("false"))),
            ),
            e.foreach(e.fld(cls, "names"), "__n", e.push(e.v("__out"), e.v("__n"))),
            e.ret(e.v("__out")),
        ),
    )
    site = nth(e, e.v("arg"), 0)
    k = nth(e, e.v("arg"), 1)
    push_cands = lambda cls_expr: e.foreach(call(e, "class_cands", cls_expr), "__cd", e.push(e.v("__out"), e.v("__cd")))
    _func(
        e,
        top,
        "cands_at",
        e.tup(t(e, "site"), _int(e)),
        e.list_type(str_t(e)),
        e.seq(
            e.let("__out", e.list_new(str_t(e))),
            e.let("__ps", call(e, "positionals", e.call_m0(site, "level"))),
            e.if_else(
                e.mb.operator_lt(k, e.fld(e.v("__ps"), "len")),
                e.seq(
                    e.let("__pn", e.call_m(e.v("__ps"), "get", k)),
                    push_cands(call(e, "class_of_node", e.v("__pn"))),
                    e.if_only(
                        call(e, "nullable", e.v("__pn")),
                        e.foreach(
                            call(e, "follow_after", e.v("__ps"), k, e.call_m0(site, "kind"), e.call_m0(site, "follow")),
                            "__fc",
                            push_cands(e.v("__fc")),
                        ),
                    ),
                ),
                e.if_only(
                    e.eq(e.call_m0(site, "kind"), e.s("group")),
                    e.foreach(e.call_m0(site, "follow"), "__fc", push_cands(e.v("__fc"))),
                ),
            ),
            e.foreach(e.call_m0(site, "accepted"), "__a", e.push(e.v("__out"), e.fld(e.v("__a"), "token"))),
            e.ret(e.v("__out")),
        ),
    )


# --- the builder API ---


def shape_new(e, view):
    return e.call(e.lower(e.fld(e.v("shape"), "new")), e.rec(p("id", _uniq(e)), p("view", view)))


def _shape_ctors(e, top):
    """The shape constructors, bound as `shape_<tag>`."""
    for tag in ["string", "bool"]:
        set_func(
            e,
            top,
            "aargvark",
            "shape_" + tag,
            e.tup(),
            t(e, "shape"),
            e.seq(e.ret(shape_new(e, union_of(e, "shape", tag)))),
        )
    for tag, arg_t, fields in [
        ("int", e.rec(p("signed", e.mb.types_bool()), p("bits", _int(e))), ["signed", "bits"]),
        ("float", e.rec(p("bits", _int(e))), ["bits"]),
        (
            "enum",
            e.rec(p("name", str_t(e)), p("doc", str_t(e)), p("choices", e.list_type(choice_t(e)))),
            ["name", "doc", "choices"],
        ),
        ("list", e.rec(p("elem", t(e, "shape")), p("sep", str_t(e))), ["elem", "sep"]),
    ]:
        checks = []
        if tag == "list":
            checks.append(
                e.if_only(
                    e.not_(or_b(e, e.eq(arg(e, "sep"), e.s("comma")), e.eq(arg(e, "sep"), e.s("space")))),
                    panic(e, e.s("a list's sep is comma or space, not "), arg(e, "sep")),
                )
            )
        set_func(
            e,
            top,
            "aargvark",
            "shape_" + tag,
            arg_t,
            t(e, "shape"),
            e.seq(
                *checks,
                e.ret(shape_new(e, union_of(e, "shape", tag, rec_of(e, tag, *[p(f, arg(e, f)) for f in fields])))),
            ),
        )
    set_func(
        e,
        top,
        "aargvark",
        "shape_pair",
        e.tup(t(e, "shape"), t(e, "shape")),
        t(e, "shape"),
        e.seq(
            e.ret(
                shape_new(
                    e,
                    union_of(
                        e,
                        "shape",
                        "pair",
                        rec_of(e, "pair", p("key", nth(e, e.v("arg"), 0)), p("value", nth(e, e.v("arg"), 1))),
                    ),
                )
            )
        ),
    )
    set_func(
        e,
        top,
        "aargvark",
        "shape_group",
        t(e, "level"),
        t(e, "shape"),
        e.seq(e.ret(shape_new(e, union_of(e, "shape", "group", rec_of(e, "group", p("level", e.v("arg"))))))),
    )


def _one_of(e, value, allowed, what):
    test = None
    for a_ in allowed:
        cmp = e.eq(value, e.s(a_))
        test = cmp if test is None else or_b(e, test, cmp)
    return e.if_only(e.not_(test), panic(e, e.s(what + " is " + " or ".join(allowed) + ", not "), value))


def _level_methods(e, top):
    """A level's `positional`, `flag` and `subcommands` (each yields the node), checked at once: the level is not
    sealed, the name is an identifier and unique in the level, the options are known."""

    def add(kind_expr, extra_checks=()):
        return e.seq(
            e.if_only(_in(e, "sealed"), panic(e, e.s("level "), _in(e, "name"), e.s(" belongs to a finished syntax"))),
            e.if_only(
                e.not_(call(e, "ident", arg(e, "name"))),
                panic(
                    e,
                    e.s("level "),
                    _in(e, "name"),
                    e.s(": the node name "),
                    arg(e, "name"),
                    e.s(" is not an identifier"),
                ),
            ),
            e.foreach(
                _in(e, "nodes"),
                "__n",
                e.if_only(
                    e.eq(e.call_m0(e.v("__n"), "name"), arg(e, "name")),
                    panic(e, e.s("level "), _in(e, "name"), e.s(" already has a node named "), arg(e, "name")),
                ),
            ),
            *extra_checks,
            e.let(
                "__node",
                e.call(
                    e.lower(e.fld(e.v("node"), "new")),
                    e.rec(p("id", _uniq(e)), p("name", arg(e, "name")), p("doc", arg(e, "doc")), p("kind", kind_expr)),
                ),
            ),
            e.push(_in(e, "nodes"), e.v("__node")),
            e.ret(e.v("__node")),
        )

    method(
        e,
        top,
        "level",
        "positional",
        e.rec(p("name", str_t(e)), p("doc", str_t(e)), p("shape", t(e, "shape"))),
        t(e, "node"),
        add(union_of(e, "node", "positional", rec_of(e, "positional", p("shape", arg(e, "shape"))))),
    )
    short_check = e.match_of(
        arg(e, "short"),
        "__sh",
        None,
        p(
            "some",
            e.seq(
                e.let("__sc", e.rec(p("v", e.int_of(0)))),
                e.foreach(_bytes(e, e.v("__sh")), "__b", e.incr(e.fld(e.v("__sc"), "v"))),
                e.if_only(
                    or_b(
                        e,
                        e.not_(e.eq(e.fld(e.v("__sc"), "v"), e.int_of(1))),
                        e.not_(call(e, "ident", e.v("__sh"))),
                    ),
                    panic(e, e.s("level "), _in(e, "name"), e.s(": a short flag is one letter, not "), e.v("__sh")),
                ),
            ),
        ),
        p("none", e.seq()),
    )
    method(
        e,
        top,
        "level",
        "flag",
        e.rec(
            p("name", str_t(e)),
            p("doc", str_t(e)),
            p("value", opt_t(e, t(e, "shape"))),
            p("count", str_t(e)),
            p("scope", str_t(e)),
            p("short", opt_t(e, str_t(e))),
        ),
        t(e, "node"),
        add(
            union_of(
                e,
                "node",
                "flag",
                rec_of(e, "flag", *[p(f, arg(e, f)) for f in ["value", "count", "scope", "short"]]),
            ),
            [
                _one_of(e, arg(e, "count"), COUNTS, "a flag's count"),
                _one_of(e, arg(e, "scope"), SCOPES, "a flag's scope"),
                short_check,
            ],
        ),
    )
    method(
        e,
        top,
        "level",
        "subcommands",
        e.rec(p("name", str_t(e)), p("doc", str_t(e)), p("choices", e.list_type(t(e, "level")))),
        t(e, "node"),
        add(union_of(e, "node", "subcommands", rec_of(e, "subcommands", p("choices", arg(e, "choices"))))),
    )
    method(e, top, "level", "seal", e.tup(), None, e.mb.set(_in(e, "sealed"), true(e)))
    method(
        e,
        top,
        "level",
        "token_set",
        str_t(e),
        None,
        e.seq(
            e.if_only(_in(e, "sealed"), panic(e, e.s("level "), _in(e, "name"), e.s(" belongs to a finished syntax"))),
            e.if_only(
                e.eq(e.v("arg"), e.s("")), panic(e, e.s("level "), _in(e, "name"), e.s(": a token is not empty"))
            ),
            e.foreach(
                _bytes(e, e.v("arg")),
                "__b",
                e.if_only(
                    or_b(e, e.eq(_byte_int(e, e.v("__b")), e.int_of(32)), e.eq(_byte_int(e, e.v("__b")), e.int_of(9))),
                    panic(e, e.s("level "), _in(e, "name"), e.s(": a token has no whitespace")),
                ),
            ),
            e.mb.set(_in(e, "token"), e.v("arg")),
        ),
    )
    method(
        e,
        top,
        "level",
        "break_help",
        e.tup(),
        None,
        e.seq(
            e.if_only(_in(e, "sealed"), panic(e, e.s("level "), _in(e, "name"), e.s(" belongs to a finished syntax"))),
            e.mb.set(_in(e, "broken"), true(e)),
        ),
    )


def _syntax_methods(e, top):
    """A syntax's `level({name, doc})` and `finish(root)`, and `syntax_new(())`."""
    method(
        e,
        top,
        "syntax",
        "level",
        e.rec(p("name", str_t(e)), p("doc", str_t(e))),
        t(e, "level"),
        e.seq(
            e.if_only(_in(e, "finished"), panic(e, e.s("the syntax is finished; no level can be added"))),
            e.if_only(
                e.not_(call(e, "ident", arg(e, "name"))),
                panic(e, e.s("the level name "), arg(e, "name"), e.s(" is not an identifier")),
            ),
            e.foreach(
                _in(e, "levels"),
                "__l",
                e.if_only(
                    e.eq(e.call_m0(e.v("__l"), "name"), arg(e, "name")),
                    panic(e, e.s("a level named "), arg(e, "name"), e.s(" already exists")),
                ),
            ),
            e.let(
                "__lv",
                e.call(
                    e.lower(e.fld(e.v("level"), "new")),
                    e.rec(
                        p("id", _uniq(e)),
                        p("name", arg(e, "name")),
                        p("doc", arg(e, "doc")),
                        p("syntax_id", _in(e, "id")),
                        p("nodes", e.list_new(lo_t(e, "node"))),
                        p("sealed", false(e)),
                        p("broken", false(e)),
                        p("token", arg(e, "name")),
                    ),
                ),
            ),
            e.push(_in(e, "levels"), e.v("__lv")),
            e.ret(e.v("__lv")),
        ),
    )
    walk_new = rec_of(
        e,
        "walk",
        p("syntax_id", _in(e, "id")),
        p("seen", e.map_new(e.mb.types_constkey(), lo_t(e, "level"))),
        p("levels", e.list_new(lo_t(e, "level"))),
        p("enum_shapes", e.list_new(lo_t(e, "shape"))),
        *[p(name, e.map_new(e.mb.types_constkey(), e.lower(_walk_map_t(e, name)))) for name in WALK_MAPS],
    )
    no_accepts = e.list_new(e.lower(rec_t(e, "accept")))
    no_follow = e.list_new(e.lower(rec_t(e, "class")))
    method(
        e,
        top,
        "syntax",
        "finish",
        t(e, "level"),
        t(e, "spec"),
        e.seq(
            e.if_only(_in(e, "finished"), panic(e, e.s("the syntax is already finished"))),
            e.mb.set(_in(e, "finished"), true(e)),
            e.foreach(_in(e, "levels"), "__l", e.call_m(e.v("__l"), "seal", e.tup())),
            e.let("__w", walk_new),
            call(e, "tree", e.v("__w"), e.v("arg")),
            e.foreach(
                _in(e, "levels"),
                "__l",
                e.if_only(
                    e.not_(e.call_m(e.fld(e.v("__w"), "seen"), "has", key(e, e.call_m0(e.v("__l"), "id")))),
                    panic(e, e.s("level "), e.call_m0(e.v("__l"), "name"), e.s(" is not reachable from the root")),
                ),
            ),
            call(e, "visit", e.v("__w"), e.v("arg"), e.s("root"), e.call_m0(e.v("arg"), "name"), no_accepts, no_follow),
            e.let("__ds", call(e, "decls_of", e.v("__w"))),
            e.ret(
                e.call(
                    e.lower(e.fld(e.v("spec"), "new")),
                    e.rec(
                        p("root", e.v("arg")),
                        p("decls", e.v("__ds")),
                        p("levels", e.fld(e.v("__w"), "levels")),
                        p("state", call(e, "state_of", e.v("__w"))),
                        *[p(name, e.fld(e.v("__w"), name)) for name in WALK_MAPS],
                    ),
                )
            ),
        ),
    )
    set_func(
        e,
        top,
        "aargvark",
        "syntax_new",
        e.tup(),
        t(e, "syntax"),
        e.seq(
            e.ret(
                e.call(
                    e.lower(e.fld(e.v("syntax"), "new")),
                    e.rec(p("id", _uniq(e)), p("levels", e.list_new(lo_t(e, "level"))), p("finished", false(e))),
                )
            )
        ),
    )


def build(e, top):
    """Everything of the host side, in the definition set `d`."""
    from . import types

    declarations(e, top)
    types.declarations(e, top)
    declare_funcs(e, top)
    types.impls(e, top)
    types.funcs(e, top)
    impls(e, top)
    _text_funcs(e, top)
    _classes(e, top)
    _overlap(e, top)
    _texts(e, top)
    _positionals(e, top)
    _tree(e, top)
    _follow_after(e, top)
    _check_shape(e, top)
    _check_names(e, top)
    _collect_enums(e, top)
    _visit(e, top)
    _help_of(e, top)
    _refs(e, top)
    _decls_of(e, top)
    _state_of(e, top)
    _cands(e, top)
    _shape_ctors(e, top)
    _level_methods(e, top)
    _syntax_methods(e, top)


VT_EXPORTS = ["bool", "string", "int", "float", "list", "map", "option", "named"]


def exports(e):
    """The host side's part of the module's record."""
    return [
        p("syntax", e.rec(p("type", t(e, "syntax")), p("new", e.v("syntax_new")))),
        p("level", e.rec(p("type", t(e, "level")))),
        p("node", e.rec(p("type", t(e, "node")))),
        p("spec", e.rec(p("type", t(e, "spec")))),
        p("vt", e.rec(p("type", t(e, "vt")), *[p(tag, e.v("vt_" + tag)) for tag in VT_EXPORTS])),
        p("decl", e.rec(p("type", t(e, "decl")))),
        p("member", e.rec(p("type", t(e, "member")))),
        p("vt_text", e.v("vt_text")),
        p("decls_text", e.v("decls_text")),
        p(
            "shape",
            e.rec(
                p("type", t(e, "shape")),
                p("choice_type", choice_t(e)),
                *[
                    p(tag, e.v("shape_" + tag))
                    for tag in ["string", "bool", "int", "float", "enum", "pair", "list", "group"]
                ],
            ),
        ),
    ]
