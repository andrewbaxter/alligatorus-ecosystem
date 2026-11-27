"""Source-expression builder: one `ModuleBuilder` per module, ids assigned in construction order.

Nodes are plain dicts in the SourceModule JSON shape (`{"id": n, "variant": {...}}`), with
variant fields inserted in codec order so the serialized module matches the Java codec byte for byte.
"""

import math
import os
import re
import sys

from . import constants

_BUILDERS = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_BUILDERS)
# Builder infrastructure frames are skipped in provenance: they build every module and name no particular one.
_INFRASTRUCTURE = {
    os.path.join(_BUILDERS, name) for name in ("module_builder.py", "source_builder.py", "build.py", "__main__.py")
}
_PROVENANCE_DEPTH = 4


def _provenance():
    """The builder lines constructing the current node, innermost first (`file:line < caller:line ...`)."""
    frames = []
    frame = sys._getframe(2)
    while frame is not None and len(frames) < _PROVENANCE_DEPTH:
        path = frame.f_code.co_filename
        if path.startswith(_BUILDERS) and path not in _INFRASTRUCTURE:
            frames.append(os.path.relpath(path, _ROOT) + ":" + str(frame.f_lineno))
        frame = frame.f_back
    return " < ".join(frames)


def _option(value):
    return {"none": None} if value is None else {"some": value}


class ModuleBuilder:
    def __init__(self):
        self._next_id = 0
        # The module constants by name: the function making each one's expression (constants.py).
        self.constants = {}
        # The module definitions by name: the function making the statements binding each one (constants.py).
        self.definitions = {}
        # The name of each read of a module definition, in the order the builders made them (a block's builder reads
        # which definitions code built after a point uses, `definition_provided`).
        self.definition_reads = []
        # The staged method bodies of implementation records: stage node id -> method key (shared_bodies.py).
        self.method_stages = {}
        # Bind node id -> the builder lines that constructed it (`merman-tool errors` names them).
        self.provenance = {}

    def _fresh_id(self):
        node_id = self._next_id
        self._next_id += 1
        return node_id

    def _node(self, kind, fields):
        return {"id": self._fresh_id(), "variant": {kind: fields}}

    def number(self, value):
        return self._node("literal", {"number": float(value)})

    def string(self, value):
        return self._node("literal", {"str": value})

    def bool(self, value):
        return self._node("literal", {"bool": value})

    def as_(self, base, target):
        return self._node("as", {"base": base, "target": target})

    def bind(self, name, value):
        node_id = self._fresh_id()
        self.provenance[node_id] = _provenance()
        return {
            "id": node_id,
            "variant": {"bind": {"name": self.string(name), "value": value}},
        }

    def bind_key(self, key, value):
        """A binding named by the constant key expression `key` (any kind of key)."""
        node = self._node("bind", {"name": key, "value": value})
        self.provenance[node["id"]] = _provenance()
        return node

    def scope_use_key(self, key):
        """The binding named by the constant key expression `key`."""
        return self._node("scope_use", key)

    def constant(self, name, make):
        """The module constant `name`: the expression `make()` bound once in the module and read here by name at
        whatever stage this is (constants.py)."""
        known = self.constants.setdefault(name, make)
        if known.__code__ is not make.__code__:
            raise AssertionError("builders: two module constants are named " + name)
        return self._node(constants.CONSTANT, name)

    def definition(self, name, make):
        """The module definition `name`: the statements `make()` binding `name`, placed once in the module before its
        first use, read here by name at whatever stage this is (constants.py)."""
        known = self.definitions.setdefault(name, make)
        if known.__code__ is not make.__code__:
            raise AssertionError("builders: two module definitions are named " + name)
        self.definition_reads.append(name)
        return self._node(constants.CONSTANT, name)

    def definition_read(self, name):
        """A read of the module definition `name` another builder already made (constants.py places it as any)."""
        if name not in self.definitions:
            raise AssertionError("builders: no module definition is named " + name)
        self.definition_reads.append(name)
        return self._node(constants.CONSTANT, name)

    def definition_provided(self, name, value):
        """A statement binding the module definition `name` to `value` (`let name = value`), the definition itself
        made in a block this one does not see (a `lower` block exporting it): the block's uses after it read this
        binding instead of placing the definition again (constants.py)."""
        if name not in self.definitions:
            raise AssertionError("builders: no module definition is named " + name)
        return self._node(constants.PROVIDED, {"name": name, "value": value})

    def copy(self, node):
        """A copy of `node` with fresh ids."""
        if isinstance(node, list):
            return [self.copy(element) for element in node]
        if not isinstance(node, dict):
            return node
        if set(node.keys()) == {"id", "variant"} and isinstance(node["variant"], dict):
            return {"id": self._fresh_id(), "variant": self.copy(node["variant"])}
        return {key: self.copy(element) for key, element in node.items()}

    def call(self, function, argument):
        name = constants.constructor_name(function, argument)
        if name is not None:
            # A builtin type constructor applied to builtin types: the module constant of that type.
            return self.constant(
                name,
                lambda: self.copy(
                    {"id": -1, "variant": {"call": {"func": function, "arg": constants.stage_free(argument)}}}
                ),
            )
        return self._node("call", {"func": function, "arg": argument})

    def pipe(self, self_, function, argument):
        """`self_ | func arg`: calls `func` with `self_` spliced into `arg` (prepended to a tuple, the `self` field of
        a record, else `(self_, arg)`)."""
        return self._node("pipe", {"self": self_, "func": function, "arg": argument})

    def field(self, base, key):
        return self._node("field", {"base": base, "key": key})

    def foreach(self, base, element_key, body):
        return self._node("foreach", {"base": base, "element_key": element_key, "body": body})

    def graft(self, expr):
        return self._node("graft", expr)

    def source_local(self, path):
        return self.call(self.builtin("source", "local"), path)

    def source_git(self, url, commit):
        return self.call(self.builtin("source", "remote", "git"), self.tuple([url, commit]))

    def source_entry(self, spec, subpath):
        """The spec of the entry `subpath` (a const string expr) under the bundle spec `spec`."""
        return self.call(self.builtin("source", "entry"), self.record_of([("spec", spec), ("subpath", subpath)]))

    def open_(self, spec):
        """`open(spec)`: the file handle of the spec's bytes (never interpreted as a module or bundle)."""
        return self.call(self.builtin("open"), spec)

    def import_record(self, entries):
        """`entries`: list of (key expr, value expr)."""
        return self._node("import", self.record(entries))

    def loop(self, body):
        return self._node("loop", body)

    def labeled(self, label, inner):
        return self._node("labeled", {"label": label, "inner": inner})

    def _return(self, label, value):
        return self._node("return", {"label": _option(label), "value": _option(value)})

    def return_(self, value):
        return self._return(None, value)

    def return_to(self, label, value):
        return self._return(label, value)

    def return_label(self, label):
        return self._return(label, None)

    def lower(self, expr):
        return self._node("lower", expr)

    def operator_binary(self, op, base, reference):
        return self._node("operator_binary", {"op": op, "base": base, "reference": reference})

    def operator_unary(self, op, base):
        return self._node("operator_unary", {"op": op, "base": base})

    def operator_add(self, base, reference):
        return self.operator_binary("add", base, reference)

    def operator_sub(self, base, reference):
        return self.operator_binary("sub", base, reference)

    def operator_mul(self, base, reference):
        return self.operator_binary("mul", base, reference)

    def operator_div(self, base, reference):
        return self.operator_binary("div", base, reference)

    def operator_mod(self, base, reference):
        return self.operator_binary("mod", base, reference)

    def operator_and(self, base, reference):
        return self.operator_binary("and", base, reference)

    def operator_or(self, base, reference):
        return self.operator_binary("or", base, reference)

    def operator_xor(self, base, reference):
        return self.operator_binary("xor", base, reference)

    def operator_shl(self, base, reference):
        return self.operator_binary("shl", base, reference)

    def operator_shr(self, base, reference):
        return self.operator_binary("shr", base, reference)

    def operator_ushr(self, base, reference):
        return self.operator_binary("ushr", base, reference)

    def operator_eq(self, base, reference):
        return self.operator_binary("eq", base, reference)

    def operator_ne(self, base, reference):
        return self.operator_binary("ne", base, reference)

    def operator_lt(self, base, reference):
        return self.operator_binary("lt", base, reference)

    def operator_le(self, base, reference):
        return self.operator_binary("le", base, reference)

    def operator_gt(self, base, reference):
        return self.operator_binary("gt", base, reference)

    def operator_ge(self, base, reference):
        return self.operator_binary("ge", base, reference)

    def operator_neg(self, base):
        return self.operator_unary("neg", base)

    def operator_bit_not(self, base):
        return self.operator_unary("bitnot", base)

    def record(self, entries):
        """`entries`: list of (key expr, value expr)."""
        return self._node("record", [{"key": key, "value": value} for key, value in entries])

    def scope_use(self, key):
        node_id = self._fresh_id()
        return {"id": node_id, "variant": {"scope_use": self.string(key)}}

    def sequence(self, exprs):
        return self._node("seq", list(exprs))

    def set(self, base, value):
        return self._node("set", {"base": base, "value": value})

    def stage(self, expr):
        return self._node("stage", expr)

    def tuple(self, values):
        return self._node("tuple", list(values))

    def builtin(self, *path):
        expr = self.scope_use("builtins")
        for segment in path:
            expr = self.field(expr, self.string(segment))
        return expr

    def log(self):
        return self.builtin("log")

    def panic(self, message):
        return self.call(self.builtin("panic"), message)

    def throw_(self, value):
        return self.call(self.builtin("throw"), value)

    def define(self):
        return self.builtin("define")

    def eval_aspect_lookup(self):
        return self.builtin("eval", "aspect_lookup")

    def eval_aspect_field_use_dynamic(self):
        return self.builtin("eval", "aspect_field_use_dynamic")

    def eval_aspect_element_use_dynamic(self):
        return self.builtin("eval", "aspect_element_use_dynamic")

    def eval_aspect_element_use_dynamic_id(self):
        return self.builtin("eval", "aspect_element_use_dynamic_id")

    def eval_aspect_set(self):
        return self.builtin("eval", "aspect_set")

    def must_reinterpret(self):
        return self.builtin("must_reinterpret")

    def reinterpret(self):
        return self.builtin("reinterpret")

    def eval_value(self):
        return self.builtin("eval", "value")

    def eval_type(self):
        return self.builtin("eval", "type")

    def eval_binding(self):
        return self.builtin("eval", "binding")

    def eval_aspect_bind(self):
        return self.builtin("eval", "aspect_bind")

    def eval_aspect_initial_bind(self):
        return self.builtin("eval", "aspect_initial_bind")

    def eval_aspect_reference(self):
        return self.builtin("eval", "aspect_reference")

    def eval_aspect_reference_id(self):
        return self.builtin("eval", "aspect_reference_id")

    def eval_reference_kind_ref(self):
        return self.call(self.builtin("eval", "reference_kind_ref"), self.tuple_of())

    def eval_reference_kind_mut(self):
        return self.call(self.builtin("eval", "reference_kind_mut"), self.tuple_of())

    def types_reference_kind_mut(self):
        return self.builtin("types", "reference_kind_mut")

    def eval_binding_slot(self):
        return self.builtin("eval", "binding_slot")

    def eval_binding_slot_dynamic(self):
        return self.builtin("eval", "binding_slot_dynamic")

    def eval_aspect_lift(self):
        return self.builtin("eval", "aspect_lift")

    def eval_aspect_int(self):
        return self.builtin("eval", "aspect_int")

    def eval_aspect_float_const(self):
        return self.builtin("eval", "aspect_float_const")

    def eval_aspect_bool_const(self):
        return self.builtin("eval", "aspect_bool_const")

    def eval_aspect_string_const(self):
        return self.builtin("eval", "aspect_string_const")

    def eval_str_utf8(self):
        return self.builtin("eval", "str_utf8")

    def eval_aspect_drop_dynamic_id(self):
        return self.builtin("eval", "aspect_drop_dynamic_id")

    def eval_aspect_consume_dynamic_id(self):
        return self.builtin("eval", "aspect_consume_dynamic_id")

    def eval_aspect_bind_dynamic_id(self):
        return self.builtin("eval", "aspect_bind_dynamic_id")

    def eval_aspect_drop_dynamic(self):
        return self.builtin("eval", "aspect_drop_dynamic")

    def eval_drop_value(self):
        return self.builtin("eval", "drop_value")

    def eval_binding_setter_consumed(self):
        return self.builtin("eval", "binding_setter_consumed")

    def eval_exit_value(self):
        return self.builtin("eval", "exit_value")

    def types_exit_value(self):
        return self.builtin("types", "exit_value")

    def eval_type_merge_default(self):
        return self.builtin("eval", "type_merge_default")

    def eval_lower_empty(self):
        return self.builtin("eval", "lower_empty")

    def types_lower_empty(self):
        return self.builtin("types", "lower_empty")

    def eval_bind_result(self):
        return self.builtin("eval", "bind_result")

    def eval_initial_bind_result(self):
        return self.builtin("eval", "initial_bind_result")

    def types_initial_bind_result(self):
        return self.builtin("types", "initial_bind_result")

    def eval_code_value(self):
        return self.builtin("eval", "code_value")

    def eval_const_eval(self):
        return self.builtin("eval", "const_eval")

    def eval_const_eval_function(self):
        return self.builtin("eval", "const_eval_function")

    def eval_target(self):
        return self.builtin("eval", "target")

    def types_aspect(self):
        return self.builtin("types", "aspect")

    def types_bool(self):
        return self.builtin("types", "bool")

    def types_bind_result(self):
        return self.builtin("types", "bind_result")

    def types_constkey(self):
        return self.builtin("types", "constkey")

    def types_code_value(self):
        return self.builtin("types", "code_value")

    def types_eresult(self):
        return self.builtin("types", "eresult")

    def types_code(self):
        return self.builtin("types", "code")

    def types_expr(self):
        return self.builtin("types", "expr")

    def types_list(self):
        return self.builtin("types", "list")

    def types_array(self):
        return self.builtin("types", "array")

    def types_map(self):
        return self.builtin("types", "map")

    def types_int_box(self):
        return self.builtin("types", "int_box")

    def types_int(self):
        return self.builtin("types", "int")

    def types_byte(self):
        return self.builtin("types", "byte")

    def types_long(self):
        return self.builtin("types", "long")

    def types_option(self):
        return self.builtin("types", "option")

    def option_some_type(self, type_expr):
        return self.call(
            self.field(self.call(self.types_option(), self.eval_type()), self.string("some")),
            type_expr,
        )

    def option_none_type(self):
        return self.call(
            self.field(self.call(self.types_option(), self.eval_type()), self.string("none")),
            self.tuple_of(),
        )

    def option_none_string(self):
        return self.call(
            self.field(self.call(self.types_option(), self.types_string()), self.string("none")),
            self.tuple_of(),
        )

    def types_string(self):
        return self.builtin("types", "string")

    def types_unique(self):
        return self.builtin("types", "unique")

    def sequence_of(self, *exprs):
        return self.sequence(exprs)

    def tuple_of(self, *values):
        return self.tuple(values)

    def record_of(self, entries):
        """`entries`: list of (key string, value expr)."""
        out = []
        for key, value in entries:
            out.append((self.string(key), value))
        return self.record(out)

    def if_of(self, cases, else_body):
        """`cases`: list of (condition, body); `else_body`: expr or None."""
        return self._node(
            "if",
            {
                "conditions": [{"condition": condition, "body": body} for condition, body in cases],
                "fallback": _option(else_body),
            },
        )

    def match_of(self, base, element_key, cases, fallback):
        """`cases`: list of (condition, body); `fallback`: expr or None."""
        return self._node(
            "match",
            {
                "base": base,
                "element_key": element_key,
                "cases": [{"condition": condition, "body": body} for condition, body in cases],
                "fallback": _option(fallback),
            },
        )

    def try_catch_finally(self, body, catch_clause, finally_block):
        """`catch_clause`: (binding name, exception type, body) or None; `finally_block`: expr or None."""
        if catch_clause is None:
            catch = None
        else:
            name, exception_type, catch_body = catch_clause
            catch = {
                "binding_name": self.string(name),
                "exception_type": exception_type,
                "body": catch_body,
            }
        return self._node(
            "try",
            {
                "body": body,
                "catch_clause": _option(catch),
                "finally_block": _option(finally_block),
            },
        )


def _java_double(value):
    """Java `Double.toString` (shortest repr digits, JDK 19+ layout)."""
    if value == 0:
        return "-0.0" if math.copysign(1.0, value) < 0 else "0.0"
    sign = "-" if value < 0 else ""
    parsed = re.fullmatch(r"(\d+)(?:\.(\d+))?(?:e([+-]\d+))?", repr(abs(value)))
    integer_part, fraction_part, exponent_part = (
        parsed.group(1),
        parsed.group(2) or "",
        parsed.group(3),
    )
    all_digits = integer_part + fraction_part
    digits = all_digits.lstrip("0")
    # value = 0.<digits> * 10^point
    point = len(integer_part) - (len(all_digits) - len(digits)) + (int(exponent_part) if exponent_part else 0)
    digits = digits.rstrip("0")
    if 1e-3 <= abs(value) < 1e7:
        if point <= 0:
            return f"{sign}0.{'0' * -point}{digits}"
        if point >= len(digits):
            return f"{sign}{digits}{'0' * (point - len(digits))}.0"
        return f"{sign}{digits[:point]}.{digits[point:]}"
    scientific_exponent = point - 1
    fraction = digits[1:] or "0"
    return f"{sign}{digits[0]}.{fraction}E{scientific_exponent}"


_ESCAPES = {
    '"': '\\"',
    "\\": "\\\\",
    "\t": "\\t",
    "\b": "\\b",
    "\n": "\\n",
    "\r": "\\r",
    "\f": "\\f",
}
_ESCAPE_PATTERN = re.compile('["\\\\\x00-\x1f  ]')


def _escape(match):
    character = match.group(0)
    escaped = _ESCAPES.get(character)
    return escaped if escaped is not None else f"\\u{ord(character):04x}"


def _encode(value, out):
    if value is None:
        out.append("null")
    elif value is True:
        out.append("true")
    elif value is False:
        out.append("false")
    elif isinstance(value, float):
        out.append(_java_double(value))
    elif isinstance(value, int):
        out.append(str(value))
    elif isinstance(value, str):
        out.append('"' + _ESCAPE_PATTERN.sub(_escape, value) + '"')
    elif isinstance(value, list):
        out.append("[")
        for i, element in enumerate(value):
            if i:
                out.append(",")
            _encode(element, out)
        out.append("]")
    else:
        out.append("{")
        for i, (key, element) in enumerate(value.items()):
            if i:
                out.append(",")
            out.append('"' + key + '":')
            _encode(element, out)
        out.append("}")


def renumber_reused(module_builder, exprs):
    """`exprs` with every node placed more than once (a builder handing one node to two places) given its own fresh id
    at each later place: a module's ids are unique, one per place. A renumbered bind keeps its provenance."""
    seen = set()

    def walk(value):
        if isinstance(value, list):
            return [walk(element) for element in value]
        if not isinstance(value, dict):
            return value
        if set(value.keys()) == {"id", "variant"} and isinstance(value["variant"], dict):
            node_id = value["id"]
            if node_id in seen:
                fresh = module_builder._fresh_id()
                if node_id in module_builder.provenance:
                    module_builder.provenance[fresh] = module_builder.provenance[node_id]
                node_id = fresh
            seen.add(node_id)
            return {"id": node_id, "variant": walk(value["variant"])}
        return {key: walk(element) for key, element in value.items()}

    return walk(exprs)


def module_json(exprs):
    """Compact SourceModule JSON matching the Java codec output."""
    out = []
    _encode({"v1": exprs}, out)
    return "".join(out)
