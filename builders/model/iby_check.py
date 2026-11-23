"""Test cases over mirror schemas (iby_mirror.py) for the ported crate tests: each case is one statement in the test
module (a `try` when a step calls the codec outside an expected-error `try`), logging a line per step; the lines the crate's assertions call for are recorded alongside (`expected`), so a
test's expected log is written from the crate's assertions, not from a run.

`Case(e, k, mirror, label)`, `k` the staged setup record (`c_<schema>`, types and variants):
- `read(var, bytes_, prefix="")`: binds `var` to the value read from `bytes_`;
- `round_trip(var, bytes_, prefix="")`: `read`, then the value written again must be `bytes_` (`rt same`);
- `check(var, path, expected)`: the value at `path` (field names, list indexes, `("var", name)` a union's variant
  payload, `"some"` an option's value, `"len"` a list's length) is `expected` (an int, bool, str, bytes, or None for
  an option that is none);
- `write(var, value, prefix="")`: binds `var` to the bytes `value` (a mirror value) writes; `write_err(value, code,
  node)`: writing fails with the error code at the node; `read_err(bytes_, code, node, offset)`: reading fails;
- `check_bytes(var, index, expected)`: a byte of written bytes; `check_variant(var, path, expected)`: the value at
`path` is the union variant named; `modify_path(new, var, path, value)`: `modify` at a path of record fields.
`stmt()` is the case's statement (an unexpected error logs `<label>: error <code> at <node> <offset>`; a case whose
codec calls are all inside expected-error tries has no catch, which could never run).
"""

from ..eco_mb import entry
from . import iby_mirror


def text_of(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, (bytes, bytearray)):
        return bytes(v).hex()
    if isinstance(v, str):
        return v
    if v is None:
        return "none"
    if isinstance(v, float):
        return repr(v)
    raise ValueError(v)


def _path_text(path):
    out = []
    for s in path:
        if isinstance(s, tuple):
            out.append(s[1])
        else:
            out.append(str(s))
    return ".".join(out) or "value"


class Case:
    def __init__(self, builder, k, m, label):
        self.builder = builder
        self.k = k
        self.m = m
        self.label = label
        self.stmts = []
        self.expected = []
        self.types = {}
        self.uncaught = []

    def _codec(self):
        return self.builder.field(self.k, "c_" + self.m.name)

    def _log(self, text_expr):
        builder = self.builder
        self.stmts.append(
            builder.call(
                builder.module_builder.log(), builder.concatenate(builder.string(self.label + ": "), text_expr)
            )
        )

    def _hex(self, expr):
        from .inarybay_dynamic_test import hex_

        return hex_(self.builder, expr)

    def _bytes(self, data):
        builder = self.builder
        ub = builder.module_builder.builtin("types", "ubyte")
        return builder.list_new(ub, *[builder.module_builder.as_(builder.number(b), ub) for b in data])

    def _call(self, fn, prefix, arg):
        """The codec's `fn` ("read" or "write") of the scope with the prefix over `arg`."""
        builder = self.builder
        return builder.call(
            builder.field(builder.use("ibd"), fn), builder.tuple(self._codec(), builder.string(prefix), arg)
        )

    def _run(self, fn, prefix, arg):
        """`_call` outside an expected-error `try`: its error reaches the case's catch (`uncaught` records it)."""
        self.uncaught.append((fn, prefix))
        return self._call(fn, prefix, arg)

    def _value(self, value, prefix):
        return iby_mirror.value(self.m, self.k, iby_mirror.root_type(self.m, prefix), value)

    def _bind(self, var, fn, prefix, arg, type_):
        self.stmts.append(self.builder.let(var, self._run(fn, prefix, arg)))
        self.types[var] = type_

    def read(self, var, data, prefix=""):
        self._bind(var, "read", prefix, self._bytes(data), iby_mirror.root_type(self.m, prefix))

    def round_trip(self, var, data, prefix=""):
        builder = self.builder
        self.read(var, data, prefix)
        back = var + "__rt"
        self.stmts.append(builder.let(back, self._run("write", prefix, builder.use(var))))
        self._log(
            builder.if_else(
                builder.equal(self._hex(builder.use(back)), builder.string(bytes(data).hex())),
                builder.string_constant("rt same"),
                builder.concatenate(builder.string("rt differs "), self._hex(builder.use(back))),
            )
        )
        self.expected.append(f"{self.label}: rt same")

    def _at(self, expr, t_, path):
        builder, m = self.builder, self.m
        for step in path:
            t_ = iby_mirror.data_of(t_)
            if step == "len":
                return builder.field(expr, "len"), ("int", True, 32)
            if step == "some":
                expr = builder.match_of(
                    expr,
                    "__so",
                    None,
                    entry("some", builder.use("__so")),
                    entry("none", builder.module_builder.panic(builder.string("check: an option is none"))),
                )
                t_ = t_[1]
            elif isinstance(step, int):
                expr = builder.call_method(expr, "get", builder.int_of(step))
                t_ = t_[1]
            elif isinstance(step, tuple) and step[0] == "var":
                variants = dict(m.unions[t_[1]])
                expr = builder.module_builder.match_of(
                    expr,
                    builder.string("__vp"),
                    [(builder.string(step[1]), builder.use("__vp"))],
                    builder.module_builder.panic(builder.string("check: another variant than " + step[1])),
                )
                t_ = variants[step[1]]
            else:
                expr = builder.field(expr, step)
                t_ = dict(m.records[t_[1]])[step]
        return expr, iby_mirror.data_of(t_)

    def _text(self, expr, t_):
        builder = self.builder
        if t_[0] == "vec":
            return self._hex(expr)
        if t_[0] == "string":
            return expr
        if t_[0] == "bool":
            return builder.if_else(expr, builder.string_constant("true"), builder.string_constant("false"))
        if t_[0] == "option":
            return builder.match_of(
                expr,
                "__ot",
                None,
                entry("some", builder.string_constant("some")),
                entry("none", builder.string_constant("none")),
            )
        return builder.to_string(expr)

    def check(self, var, path, expected):
        expr, t_ = self._at(self.builder.use(var), self.types[var], path)
        self._log(self.builder.concatenate(self.builder.string(_path_text(path) + " = "), self._text(expr, t_)))
        exp = "some" if t_[0] == "option" and expected is not None else text_of(expected)
        self.expected.append(f"{self.label}: {_path_text(path)} = {exp}")

    def write(self, var, value, prefix=""):
        self._bind(var, "write", prefix, self._value(value, prefix), ("vec",))

    def modify(self, new, var, field, value):
        """Binds `new` to a copy of the record `var` with `field` set to the mirror value `value`."""
        self.modify_path(new, var, [field], value)

    def write_var(self, out, var, prefix=""):
        """Binds `out` to the bytes the value `var` writes."""
        self._bind(out, "write", prefix, self.builder.use(var), ("vec",))

    def read_var(self, var, data_var, prefix=""):
        """Binds `var` to the value read from the bytes bound as `data_var`."""
        self._bind(var, "read", prefix, self.builder.use(data_var), iby_mirror.root_type(self.m, prefix))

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

    def _expect_err(self, attempt, code, node, offset, what):
        from .inarybay_dynamic_test import err_text

        builder = self.builder
        self.stmts.append(
            builder.module_builder.try_catch_finally(
                builder.sequence(
                    attempt,
                    builder.call(builder.module_builder.log(), builder.string(f"{self.label}: {what} without error")),
                ),
                (
                    "__err",
                    builder.field(builder.use("ibd"), "error", "type"),
                    builder.call(
                        builder.module_builder.log(),
                        builder.concatenate(
                            builder.string(f"{self.label}: {what} error "), err_text(builder, builder.use("__err"))
                        ),
                    ),
                ),
                None,
            )
        )
        self.expected.append(f"{self.label}: {what} error {code} at {node} {'-' if offset is None else offset}")

    def _fails(self, fn, prefix, arg, code, node, offset):
        self._expect_err(self.builder.let("__f", self._call(fn, prefix, arg)), code, node, offset, fn)

    def write_err(self, value, code, node, prefix=""):
        self._fails("write", prefix, self._value(value, prefix), code, node, None)

    def write_var_err(self, var, code, node, prefix=""):
        self._fails("write", prefix, self.builder.use(var), code, node, None)

    def read_err(self, data, code, node, offset, prefix=""):
        self._fails("read", prefix, self._bytes(data), code, node, offset)

    def check_variant(self, var, path, expected):
        """The value at `path` (as `check`) is a union value of the variant named `expected`."""
        builder = self.builder
        expr, t_ = self._at(builder.use(var), self.types[var], path)
        names = [name for name, _ in self.m.unions[t_[1]]]
        text = builder.module_builder.match_of(
            expr,
            builder.string("__vn"),
            [(builder.string(name), builder.string_constant(name)) for name in names],
            None,
        )
        self._log(builder.concatenate(builder.string(_path_text(path) + " variant = "), text))
        self.expected.append(f"{self.label}: {_path_text(path)} variant = {expected}")

    def modify_path(self, new, var, path, value):
        """`modify` at a path of record fields: binds `new` to a copy of `var` with the field at `path` set to the
        mirror value `value`."""
        builder = self.builder
        t_ = self.types[var]
        for f in path:
            t_ = dict(self.m.records[iby_mirror.data_of(t_)[1]])[f]
        self.stmts.append(builder.let(new, builder.use(var)))
        self.stmts.append(
            builder.module_builder.set(
                builder.field(builder.use(new), *path), iby_mirror.value(self.m, self.k, t_, value)
            )
        )
        self.types[new] = self.types[var]

    def stmt(self):
        from .inarybay_dynamic_test import err_text

        builder = self.builder
        if not self.uncaught:
            return builder.sequence(*self.stmts)
        return builder.module_builder.try_catch_finally(
            builder.sequence(*self.stmts),
            (
                "__err",
                builder.field(builder.use("ibd"), "error", "type"),
                builder.call(
                    builder.module_builder.log(),
                    builder.concatenate(
                        builder.string(self.label + ": error "), err_text(builder, builder.use("__err"))
                    ),
                ),
            ),
            None,
        )
