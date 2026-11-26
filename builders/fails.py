"""Compile errors in host code are returned results, never thrown: a host function that can fail returns
`eresult(T)` (`target_builder.function_fails`), and its body is written as if failures left it directly.

The builders mark, and this module resolves once the whole module is built (when every failing function is known):

- a failure (`fail_errors(errors)`, behind `fail_error`/`must_ok`) becomes a return of `eresult(T).errs(errors)` from
  the enclosing failing host function or result boundary;
- a call to one of the module's failing host functions is unwrapped: its value, or a return of its errors from the
  enclosing failing function or boundary; outside any (in a method, which handles results itself) it stays the
  result it is;
- a failing host function's returns give `eresult(T).ok(value)`;
- a result boundary (`as_eresult(expr, T)`) is `expr` as an `eresult(T)`: a block whose failures return its errors.

A stage is code of another level: nothing inside one belongs to the enclosing function. A failure left over after
resolution (outside any failing function or boundary) is a builder bug, reported when the module is built.
"""

FAIL = "__fail"
FAILING_FUNCTION = "__failing_function"
BOUNDARY = "__as_eresult"


def _is_node(expression):
    return (
        isinstance(expression, dict)
        and set(expression.keys()) == {"id", "variant"}
        and isinstance(expression["variant"], dict)
    )


def _kind(node):
    ((kind, payload),) = node["variant"].items()
    return kind, payload


def _called_name(node):
    """The name of the host function `node` calls when it is `call(lower(scope_use("name")), arg)`."""
    kind, payload = _kind(node)
    if kind != "call":
        return None
    function = payload["func"]
    if not _is_node(function):
        return None
    function_kind, function_payload = _kind(function)
    if function_kind != "lower" or not _is_node(function_payload):
        return None
    use_kind, use_payload = _kind(function_payload)
    if use_kind != "scope_use" or not _is_node(use_payload):
        return None
    literal_kind, literal_payload = _kind(use_payload)
    if literal_kind != "literal" or not isinstance(literal_payload, dict) or "str" not in literal_payload:
        return None
    return literal_payload["str"]


class _Target:
    def __init__(self, label, result_type, function, value_type=None):
        self.label = label
        self.result_type = result_type
        self.function = function
        # A boxed failing function's primitive result: its returned values are converted to `result_type`.
        self.value_type = value_type


class Resolver:
    def __init__(self, builder):
        self.builder = builder
        self.failing = set(builder.fail_types)
        # The primitive result type of each failing function carried boxed, read back as it when unwrapped.
        self.unbox = {
            name: result_type for name, (result_type, boxed) in builder.fail_types.items() if boxed is not None
        }
        self.labels = 0

    def _errors(self, target, errors):
        return self.builder.module_builder.return_to(
            target.label, self.builder.eresult_errors(target.result_type, errors)
        )

    def _unwrap(self, target, call):
        builder = self.builder
        return builder.match_eresult(
            call,
            "__failing_result",
            builder.use("__failing_result"),
            self._errors(target, builder.use("__failing_result")),
        )

    def _fresh(self):
        self.labels += 1
        return "__boundary_" + str(self.labels)

    def walk(self, expression, target, top=False):
        """`expression` with its failures resolved against `target` (None outside any failing function or boundary);
        `top`: `expression` is in the top block of a failing function, where an unlabeled return returns from the
        function."""
        if isinstance(expression, list):
            return [self.walk(element, target, top) for element in expression]
        if not _is_node(expression):
            if isinstance(expression, dict):
                return {key: self.walk(value, target, top) for key, value in expression.items()}
            return expression
        kind, payload = _kind(expression)
        builder = self.builder
        if kind == FAIL:
            if target is None:
                raise AssertionError("builders: a failure outside any failing host function or result boundary")
            return self._errors(target, self.walk(payload, target))
        if kind == FAILING_FUNCTION:
            return self._function_body(
                payload["body"], _Target("method", payload["result_type"], True, payload["value_type"])
            )
        if kind == BOUNDARY:
            return self._boundary(payload["expr"], payload["result_type"], target)
        if kind == "stage":
            return {"id": expression["id"], "variant": {"stage": self.walk(payload, None)}}
        if kind == "return" and target is not None and target.function:
            label = payload["label"]
            to_function = label == {"some": "method"} or (label == {"none": None} and top)
            if to_function and "some" in payload["value"]:
                returned = self.walk(payload["value"]["some"], target)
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
        return {"id": expression["id"], "variant": {kind: self.walk(payload, target, inner_top)}}

    def _call(self, expression, target):
        """The call `expression` with its argument resolved."""
        payload = _kind(expression)[1]
        return {
            "id": expression["id"],
            "variant": {"call": {"func": payload["func"], "arg": self.walk(payload["arg"], target)}},
        }

    def _function_body(self, body_, target):
        from .target_builder import returns_to

        kind, payload = _kind(body_)
        if kind == "labeled" and payload["label"] == "method" and _kind(payload["inner"])[0] == "seq":
            seq_node = payload["inner"]
        elif kind == "seq":
            seq_node = body_
        else:
            raise AssertionError("builders: a failing host function's body is a sequence")
        statements = [self.walk(statement, target, top=True) for statement in _kind(seq_node)[1]]
        resolved = {"id": seq_node["id"], "variant": {"seq": statements}}
        if returns_to(resolved, "method"):
            return self.builder.module_builder.labeled("method", resolved)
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
