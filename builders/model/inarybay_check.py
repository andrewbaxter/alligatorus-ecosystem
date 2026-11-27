"""Test cases over mirror schemas (inarybay_mirror.py) for the ported crate tests: each case is one statement in the
test module (a `try` when a step calls the codec outside an expected-error `try`), logging a line per step; the lines
the crate's assertions call for are recorded alongside (`expected`), so a test's expected log is written from the
crate's assertions, not from a run.

`Case(builder, setup, mirror, label, vectors)`, `setup` the setup record (`codec_<schema>`, types and variants),
`vectors` the module's byte vectors (`Vectors`: each bound once at the module's top level, the cases use its name):
- `read(var, bytes_, prefix="")`: binds `var` to the value read from `bytes_`;
- `round_trip(var, bytes_, prefix="")`: `read`, then the value written again must be `bytes_` (`rt same`);
- `check(var, path, expected)`: the value at `path` (field names, list indexes, `("variant", name)` a union's variant
  payload, `"some"` an option's value, `"len"` a list's length) is `expected` (an int, bool, str, bytes, or None for
  an option that is none);
- `write(var, value, prefix="")`: binds `var` to the bytes `value` (a mirror value) writes; `write_error(value, code,
  node)`: writing fails with the error code at the node; `read_error(bytes_, code, node, offset)`: reading fails;
- `check_bytes(var, index, expected)`: a byte of written bytes; `check_variant(var, path, expected)`: the value at
`path` is the union variant named; `modify_path(new, var, path, value)`: `modify` at a path of record fields.
`statement()` is the case's statement (an unexpected error logs `<label>: error <code> at <node> <offset>`; a case whose
codec calls are all inside expected-error tries has no catch, which could never run).
"""

from ..source_builder import entry
from . import inarybay_mirror


def text_of(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).hex()
    if isinstance(value, str):
        return value
    if value is None:
        return "none"
    if isinstance(value, float):
        return repr(value)
    raise ValueError(value)


def _path_text(path):
    out = []
    for step in path:
        if isinstance(step, tuple):
            out.append(step[1])
        else:
            out.append(str(step))
    return ".".join(out) or "value"


class Vectors:
    """The byte vectors of a test module's cases: each distinct one bound once (`statements`, at the module's top level
    before the cases), `use(data)` its name."""

    def __init__(self, builder):
        self.builder = builder
        self.names = {}
        self.statements = []

    def use(self, data):
        builder = self.builder
        key = bytes(data)
        if key not in self.names:
            name = f"bytes_vector_{len(self.names)}"
            self.names[key] = name
            ubyte = builder.module_builder.builtin("types", "ubyte")
            self.statements.append(
                builder.let(
                    name,
                    builder.list_new(ubyte, *[builder.module_builder.as_(builder.number(byte), ubyte) for byte in key]),
                )
            )
        return builder.use(self.names[key])


class Case:
    def __init__(self, builder, setup, mirror, label, vectors):
        self.builder = builder
        self.setup = setup
        self.vectors = vectors
        self.mirror = mirror
        self.label = label
        self.statements = []
        self.expected = []
        self.types = {}
        self.uncaught = []

    def _codec(self):
        return self.builder.field(self.setup, "codec_" + self.mirror.name)

    def _log(self, text_expr):
        builder = self.builder
        self.statements.append(
            builder.call(
                builder.module_builder.log(), builder.concatenate(builder.string(self.label + ": "), text_expr)
            )
        )

    def _hex(self, expr):
        from .inarybay_dynamic_test import hex_

        return hex_(self.builder, expr)

    def _call(self, operation, prefix, argument):
        """The codec's function `operation` ("read" or "write") of the scope with the prefix over `argument`."""
        builder = self.builder
        return builder.call(
            builder.field(builder.use("inarybay_dynamic"), operation),
            builder.tuple(self._codec(), builder.string(prefix), argument),
        )

    def _run(self, operation, prefix, argument):
        """`_call` outside an expected-error `try`: its error reaches the case's catch (`uncaught` records it)."""
        self.uncaught.append((operation, prefix))
        return self._call(operation, prefix, argument)

    def _value(self, value, prefix):
        return inarybay_mirror.value(self.mirror, self.setup, inarybay_mirror.root_type(self.mirror, prefix), value)

    def _bind(self, var, operation, prefix, argument, type_):
        self.statements.append(self.builder.let(var, self._run(operation, prefix, argument)))
        self.types[var] = type_

    def read(self, var, data, prefix=""):
        self._bind(var, "read", prefix, self.vectors.use(data), inarybay_mirror.root_type(self.mirror, prefix))

    def round_trip(self, var, data, prefix=""):
        builder = self.builder
        self.read(var, data, prefix)
        back = var + "__round_trip"
        self.statements.append(builder.let(back, self._run("write", prefix, builder.use(var))))
        self._log(
            builder.if_else(
                builder.equal(self._hex(builder.use(back)), builder.string(bytes(data).hex())),
                builder.string_constant("rt same"),
                builder.concatenate(builder.string("rt differs "), self._hex(builder.use(back))),
            )
        )
        self.expected.append(f"{self.label}: rt same")

    def _at(self, expr, type_, path):
        builder, mirror = self.builder, self.mirror
        for step in path:
            type_ = inarybay_mirror.data_of(type_)
            if step == "len":
                return builder.field(expr, "len"), ("int", True, 32)
            if step == "some":
                expr = builder.match_of(
                    expr,
                    "__some",
                    None,
                    entry("some", builder.use("__some")),
                    entry("none", builder.module_builder.panic(builder.string("check: an option is none"))),
                )
                type_ = type_[1]
            elif isinstance(step, int):
                expr = builder.call_method(expr, "get", builder.int_of(step))
                type_ = type_[1]
            elif isinstance(step, tuple) and step[0] == "variant":
                variants = dict(mirror.unions[type_[1]])
                expr = builder.module_builder.match_of(
                    expr,
                    builder.string("__variant_payload"),
                    [(builder.string(step[1]), builder.use("__variant_payload"))],
                    builder.module_builder.panic(builder.string("check: another variant than " + step[1])),
                )
                type_ = variants[step[1]]
            else:
                expr = builder.field(expr, step)
                type_ = dict(mirror.records[type_[1]])[step]
        return expr, inarybay_mirror.data_of(type_)

    def _text(self, expr, type_):
        builder = self.builder
        if type_[0] == "vec":
            return self._hex(expr)
        if type_[0] == "string":
            return expr
        if type_[0] == "bool":
            return builder.if_else(expr, builder.string_constant("true"), builder.string_constant("false"))
        if type_[0] == "option":
            return builder.match_of(
                expr,
                "__option",
                None,
                entry("some", builder.string_constant("some")),
                entry("none", builder.string_constant("none")),
            )
        return builder.to_string(expr)

    def check(self, var, path, expected):
        expr, type_ = self._at(self.builder.use(var), self.types[var], path)
        self._log(self.builder.concatenate(self.builder.string(_path_text(path) + " = "), self._text(expr, type_)))
        expected_text = "some" if type_[0] == "option" and expected is not None else text_of(expected)
        self.expected.append(f"{self.label}: {_path_text(path)} = {expected_text}")

    def write(self, var, value, prefix=""):
        self._bind(var, "write", prefix, self._value(value, prefix), ("vec",))

    def modify(self, new, var, field, value):
        """Binds `new` to a copy of the record `var` with `field` set to the mirror value `value`."""
        self.modify_path(new, var, [field], value)

    def write_binding(self, out, var, prefix=""):
        """Binds `out` to the bytes the value `var` writes."""
        self._bind(out, "write", prefix, self.builder.use(var), ("vec",))

    def read_binding(self, var, data_var, prefix=""):
        """Binds `var` to the value read from the bytes bound as `data_var`."""
        self._bind(var, "read", prefix, self.builder.use(data_var), inarybay_mirror.root_type(self.mirror, prefix))

    def check_bytes(self, var, index, expected):
        builder = self.builder
        self._log(
            builder.concatenate(
                builder.string(f"{var}[{index}] = "),
                builder.to_string(builder.call_method(builder.use(var), "get", builder.int_of(index))),
            )
        )
        self.expected.append(f"{self.label}: {var}[{index}] = {expected}")

    def bytes_equal(self, var, data):
        builder = self.builder
        self._log(builder.concatenate(builder.string(var + " = "), self._hex(builder.use(var))))
        self.expected.append(f"{self.label}: {var} = {bytes(data).hex()}")

    def _expect_error(self, attempt, code, node, offset, what):
        from .inarybay_dynamic_test import error_text

        builder = self.builder
        self.statements.append(
            builder.module_builder.try_catch_finally(
                builder.sequence(
                    attempt,
                    builder.call(builder.module_builder.log(), builder.string(f"{self.label}: {what} without error")),
                ),
                (
                    "__error",
                    builder.field(builder.use("inarybay_dynamic"), "error", "type"),
                    builder.call(
                        builder.module_builder.log(),
                        builder.concatenate(
                            builder.string(f"{self.label}: {what} error "), error_text(builder, builder.use("__error"))
                        ),
                    ),
                ),
                None,
            )
        )
        self.expected.append(f"{self.label}: {what} error {code} at {node} {'-' if offset is None else offset}")

    def _fails(self, operation, prefix, argument, code, node, offset):
        self._expect_error(
            self.builder.let("__failing", self._call(operation, prefix, argument)), code, node, offset, operation
        )

    def write_error(self, value, code, node, prefix=""):
        self._fails("write", prefix, self._value(value, prefix), code, node, None)

    def write_binding_error(self, var, code, node, prefix=""):
        self._fails("write", prefix, self.builder.use(var), code, node, None)

    def read_error(self, data, code, node, offset, prefix=""):
        self._fails("read", prefix, self.vectors.use(data), code, node, offset)

    def check_variant(self, var, path, expected):
        """The value at `path` (as `check`) is a union value of the variant named `expected`."""
        builder = self.builder
        expr, type_ = self._at(builder.use(var), self.types[var], path)
        names = [name for name, _ in self.mirror.unions[type_[1]]]
        text = builder.module_builder.match_of(
            expr,
            builder.string("__variant"),
            [(builder.string(name), builder.string_constant(name)) for name in names],
            None,
        )
        self._log(builder.concatenate(builder.string(_path_text(path) + " variant = "), text))
        self.expected.append(f"{self.label}: {_path_text(path)} variant = {expected}")

    def modify_path(self, new, var, path, value):
        """`modify` at a path of record fields: binds `new` to a copy of `var` with the field at `path` set to the
        mirror value `value`."""
        builder = self.builder
        type_ = self.types[var]
        for field in path:
            type_ = dict(self.mirror.records[inarybay_mirror.data_of(type_)[1]])[field]
        self.statements.append(builder.let(new, builder.use(var)))
        self.statements.append(
            builder.module_builder.set(
                builder.field(builder.use(new), *path), inarybay_mirror.value(self.mirror, self.setup, type_, value)
            )
        )
        self.types[new] = self.types[var]

    def statement(self):
        from .inarybay_dynamic_test import error_text

        builder = self.builder
        if not self.uncaught:
            return builder.sequence(*self.statements)
        return builder.module_builder.try_catch_finally(
            builder.sequence(*self.statements),
            (
                "__error",
                builder.field(builder.use("inarybay_dynamic"), "error", "type"),
                builder.call(
                    builder.module_builder.log(),
                    builder.concatenate(
                        builder.string(self.label + ": error "), error_text(builder, builder.use("__error"))
                    ),
                ),
            ),
            None,
        )
