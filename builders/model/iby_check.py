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

from ..eco_mb import p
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
    def __init__(self, e, k, m, label):
        self.e = e
        self.k = k
        self.m = m
        self.label = label
        self.stmts = []
        self.expected = []
        self.types = {}
        self.uncaught = []

    def _codec(self):
        return self.e.fld(self.k, "c_" + self.m.name)

    def _log(self, text_expr):
        e = self.e
        self.stmts.append(e.call(e.mb.log(), e.cat(e.s(self.label + ": "), text_expr)))

    def _hex(self, expr):
        from .inarybay_dynamic_test import hex_

        return hex_(self.e, expr)

    def _bytes(self, data):
        e = self.e
        ub = e.mb.builtin("types", "ubyte")
        return e.list_new(ub, *[e.mb.as_(e.n(b), ub) for b in data])

    def _call(self, fn, prefix, arg):
        """The codec's `fn` ("read" or "write") of the scope with the prefix over `arg`."""
        e = self.e
        return e.call(e.fld(e.v("ibd"), fn), e.tup(self._codec(), e.s(prefix), arg))

    def _run(self, fn, prefix, arg):
        """`_call` outside an expected-error `try`: its error reaches the case's catch (`uncaught` records it)."""
        self.uncaught.append((fn, prefix))
        return self._call(fn, prefix, arg)

    def _value(self, value, prefix):
        return iby_mirror.value(self.m, self.k, iby_mirror.root_type(self.m, prefix), value)

    def _bind(self, var, fn, prefix, arg, type_):
        self.stmts.append(self.e.let(var, self._run(fn, prefix, arg)))
        self.types[var] = type_

    def read(self, var, data, prefix=""):
        self._bind(var, "read", prefix, self._bytes(data), iby_mirror.root_type(self.m, prefix))

    def round_trip(self, var, data, prefix=""):
        e = self.e
        self.read(var, data, prefix)
        back = var + "__rt"
        self.stmts.append(e.let(back, self._run("write", prefix, e.v(var))))
        self._log(
            e.if_else(
                e.eq(self._hex(e.v(back)), e.s(bytes(data).hex())),
                e.dstr("rt same"),
                e.cat(e.s("rt differs "), self._hex(e.v(back))),
            )
        )
        self.expected.append(f"{self.label}: rt same")

    def _at(self, expr, t_, path):
        e, m = self.e, self.m
        for step in path:
            t_ = iby_mirror.data_of(t_)
            if step == "len":
                return e.fld(expr, "len"), ("int", True, 32)
            if step == "some":
                expr = e.match_of(
                    expr, "__so", None, p("some", e.v("__so")), p("none", e.mb.panic(e.s("check: an option is none")))
                )
                t_ = t_[1]
            elif isinstance(step, int):
                expr = e.call_m(expr, "get", e.int_of(step))
                t_ = t_[1]
            elif isinstance(step, tuple) and step[0] == "var":
                variants = dict(m.unions[t_[1]])
                expr = e.mb.match_of(
                    expr,
                    e.s("__vp"),
                    [(e.s(step[1]), e.v("__vp"))],
                    e.mb.panic(e.s("check: another variant than " + step[1])),
                )
                t_ = variants[step[1]]
            else:
                expr = e.fld(expr, step)
                t_ = dict(m.records[t_[1]])[step]
        return expr, iby_mirror.data_of(t_)

    def _text(self, expr, t_):
        e = self.e
        if t_[0] == "vec":
            return self._hex(expr)
        if t_[0] == "string":
            return expr
        if t_[0] == "bool":
            return e.if_else(expr, e.dstr("true"), e.dstr("false"))
        if t_[0] == "option":
            return e.match_of(expr, "__ot", None, p("some", e.dstr("some")), p("none", e.dstr("none")))
        return e.to_str(expr)

    def check(self, var, path, expected):
        expr, t_ = self._at(self.e.v(var), self.types[var], path)
        self._log(self.e.cat(self.e.s(_path_text(path) + " = "), self._text(expr, t_)))
        exp = "some" if t_[0] == "option" and expected is not None else text_of(expected)
        self.expected.append(f"{self.label}: {_path_text(path)} = {exp}")

    def write(self, var, value, prefix=""):
        self._bind(var, "write", prefix, self._value(value, prefix), ("vec",))

    def modify(self, new, var, field, value):
        """Binds `new` to a copy of the record `var` with `field` set to the mirror value `value`."""
        self.modify_path(new, var, [field], value)

    def write_var(self, out, var, prefix=""):
        """Binds `out` to the bytes the value `var` writes."""
        self._bind(out, "write", prefix, self.e.v(var), ("vec",))

    def read_var(self, var, data_var, prefix=""):
        """Binds `var` to the value read from the bytes bound as `data_var`."""
        self._bind(var, "read", prefix, self.e.v(data_var), iby_mirror.root_type(self.m, prefix))

    def check_bytes(self, var, index, expected):
        e = self.e
        self._log(e.cat(e.s(f"{var}[{index}] = "), e.to_str(e.call_m(e.v(var), "get", e.int_of(index)))))
        self.expected.append(f"{self.label}: {var}[{index}] = {expected}")

    def bytes_equal(self, var, data):
        e = self.e
        self._log(e.cat(e.s(var + " = "), self._hex(e.v(var))))
        self.expected.append(f"{self.label}: {var} = {bytes(data).hex()}")

    def _expect_err(self, attempt, code, node, offset, what):
        from .inarybay_dynamic_test import err_text

        e = self.e
        self.stmts.append(
            e.mb.try_catch_finally(
                e.seq(attempt, e.call(e.mb.log(), e.s(f"{self.label}: {what} without error"))),
                (
                    "__err",
                    e.fld(e.v("ibd"), "error", "type"),
                    e.call(e.mb.log(), e.cat(e.s(f"{self.label}: {what} error "), err_text(e, e.v("__err")))),
                ),
                None,
            )
        )
        self.expected.append(f"{self.label}: {what} error {code} at {node} {'-' if offset is None else offset}")

    def _fails(self, fn, prefix, arg, code, node, offset):
        self._expect_err(self.e.let("__f", self._call(fn, prefix, arg)), code, node, offset, fn)

    def write_err(self, value, code, node, prefix=""):
        self._fails("write", prefix, self._value(value, prefix), code, node, None)

    def write_var_err(self, var, code, node, prefix=""):
        self._fails("write", prefix, self.e.v(var), code, node, None)

    def read_err(self, data, code, node, offset, prefix=""):
        self._fails("read", prefix, self._bytes(data), code, node, offset)

    def check_variant(self, var, path, expected):
        """The value at `path` (as `check`) is a union value of the variant named `expected`."""
        e = self.e
        expr, t_ = self._at(e.v(var), self.types[var], path)
        names = [name for name, _ in self.m.unions[t_[1]]]
        text = e.mb.match_of(expr, e.s("__vn"), [(e.s(name), e.dstr(name)) for name in names], None)
        self._log(e.cat(e.s(_path_text(path) + " variant = "), text))
        self.expected.append(f"{self.label}: {_path_text(path)} variant = {expected}")

    def modify_path(self, new, var, path, value):
        """`modify` at a path of record fields: binds `new` to a copy of `var` with the field at `path` set to the
        mirror value `value`."""
        e = self.e
        t_ = self.types[var]
        for f in path:
            t_ = dict(self.m.records[iby_mirror.data_of(t_)[1]])[f]
        self.stmts.append(e.let(new, e.v(var)))
        self.stmts.append(e.mb.set(e.fld(e.v(new), *path), iby_mirror.value(self.m, self.k, t_, value)))
        self.types[new] = self.types[var]

    def stmt(self):
        from .inarybay_dynamic_test import err_text

        e = self.e
        if not self.uncaught:
            return e.seq(*self.stmts)
        return e.mb.try_catch_finally(
            e.seq(*self.stmts),
            (
                "__err",
                e.fld(e.v("ibd"), "error", "type"),
                e.call(e.mb.log(), e.cat(e.s(self.label + ": error "), err_text(e, e.v("__err")))),
            ),
            None,
        )
