"""Compile errors in host code are returned results, never thrown: a host function that can fail returns
`eresult(T)` (`target_mb.fn_fails`), and its body is written as if failures left it directly.

The builders mark, and this module resolves once the whole module is built (when every failing function is known):

- a failure (`fail_errs(errors)`, behind `fail_err`/`must_ok`) becomes a return of `eresult(T).errs(errors)` from the
  enclosing failing host function or result boundary;
- a call to one of the module's failing host functions is unwrapped: its value, or a return of its errors from the
  enclosing failing function or boundary; outside any (in a method, which handles results itself) it stays the
  result it is;
- a failing host function's returns give `eresult(T).ok(value)`;
- a result boundary (`as_er(expr, T)`) is `expr` as an `eresult(T)`: a block whose failures return its errors.

A stage is code of another level: nothing inside one belongs to the enclosing function. A failure left over after
resolution (outside any failing function or boundary) is a builder bug, reported when the module is built.
"""

FAIL = "__fail"
FAILING_FN = "__failing_fn"
BOUNDARY = "__as_er"


def _is_node(expression):
    return (
        isinstance(expression, dict)
        and set(expression.keys()) == {"id", "variant"}
        and isinstance(expression["variant"], dict)
    )


def _kind(node):
    ((kind, v),) = node["variant"].items()
    return kind, v


def _called_name(node):
    """The name of the host function `node` calls when it is `call(lower(scope_use("name")), arg)`."""
    kind, v = _kind(node)
    if kind != "call":
        return None
    func = v["func"]
    if not _is_node(func):
        return None
    fk, fv = _kind(func)
    if fk != "lower" or not _is_node(fv):
        return None
    sk, sv = _kind(fv)
    if sk != "scope_use" or not _is_node(sv):
        return None
    lk, lv = _kind(sv)
    if lk != "literal" or not isinstance(lv, dict) or "str" not in lv:
        return None
    return lv["str"]


class _Target:
    def __init__(self, label, result_type, fn, value_type=None):
        self.label = label
        self.result_type = result_type
        self.fn = fn
        # A boxed failing function's primitive result: its returned values are converted to `result_type`.
        self.value_type = value_type


class Resolver:
    def __init__(self, builder):
        self.builder = builder
        self.failing = set(builder.fail_types)
        # The primitive result type of each failing function carried boxed, read back as it when unwrapped.
        self.unbox = {n: t for n, (t, b) in builder.fail_types.items() if b is not None}
        self.labels = 0

    def _errs(self, target, errs):
        return self.builder.module_builder.return_to(
            target.label, self.builder.eresult_errors(target.result_type, errs)
        )

    def _unwrap(self, target, call):
        builder = self.builder
        return builder.match_eresult(call, "__fr", builder.use("__fr"), self._errs(target, builder.use("__fr")))

    def _fresh(self):
        self.labels += 1
        return "__er" + str(self.labels)

    def walk(self, expression, target, top=False):
        """`x` with its failures resolved against `target` (None outside any failing function or boundary); `top`:
        `x` is in the top block of a failing function, where an unlabeled return returns from the function."""
        if isinstance(expression, list):
            return [self.walk(i, target, top) for i in expression]
        if not _is_node(expression):
            if isinstance(expression, dict):
                return {k: self.walk(v, target, top) for k, v in expression.items()}
            return expression
        kind, v = _kind(expression)
        builder = self.builder
        if kind == FAIL:
            if target is None:
                raise AssertionError("builders: a failure outside any failing host function or result boundary")
            return self._errs(target, self.walk(v, target))
        if kind == FAILING_FN:
            return self._fn_body(v["body"], _Target("m", v["result_type"], True, v["value_type"]))
        if kind == BOUNDARY:
            return self._boundary(v["expr"], v["result_type"], target)
        if kind == "stage":
            return {"id": expression["id"], "variant": {"stage": self.walk(v, None)}}
        if kind == "return" and target is not None and target.fn:
            label = v["label"]
            to_fn = label == {"some": "m"} or (label == {"none": None} and top)
            if to_fn and "some" in v["value"]:
                returned = self.walk(v["value"]["some"], target)
                if target.value_type is not None:
                    returned = builder.module_builder.as_(returned, target.result_type)
                value = builder.eresult_ok(target.result_type, returned)
                return {"id": expression["id"], "variant": {"return": {"label": label, "value": {"some": value}}}}
        if kind == "call" and target is not None and _called_name(expression) in self.failing:
            name = _called_name(expression)
            unwrapped = self._unwrap(target, self._call(expression, target))
            if name in self.unbox:
                return builder.module_builder.as_(unwrapped, builder.lower(self.unbox[name]))
            return unwrapped
        # A return inside a nested block returns to that block, not from the function.
        inner_top = top and kind not in ("seq", "labeled")
        return {"id": expression["id"], "variant": {kind: self.walk(v, target, inner_top)}}

    def _call(self, expression, target):
        """The call `x` with its argument resolved."""
        v = _kind(expression)[1]
        return {"id": expression["id"], "variant": {"call": {"func": v["func"], "arg": self.walk(v["arg"], target)}}}

    def _fn_body(self, body_, target):
        from .target_mb import returns_to

        kind, v = _kind(body_)
        if kind == "labeled" and v["label"] == "m" and _kind(v["inner"])[0] == "seq":
            seq_node = v["inner"]
        elif kind == "seq":
            seq_node = body_
        else:
            raise AssertionError("builders: a failing host function's body is a sequence")
        stmts = [self.walk(s, target, top=True) for s in _kind(seq_node)[1]]
        resolved = {"id": seq_node["id"], "variant": {"seq": stmts}}
        if returns_to(resolved, "m"):
            return self.builder.module_builder.labeled("m", resolved)
        return resolved

    def _boundary(self, expr, result_type, target):
        builder = self.builder
        if _called_name(expr) in self.failing:
            # A failing call kept as the result it is.
            return self._call(expr, target)
        label = self._fresh()
        body_ = self.walk(expr, _Target(label, result_type, False))
        return builder.module_builder.labeled(
            label, builder.sequence(builder.module_builder.return_to(label, builder.eresult_ok(result_type, body_)))
        )


def resolve(builder, exprs):
    return Resolver(builder).walk(exprs, None)
