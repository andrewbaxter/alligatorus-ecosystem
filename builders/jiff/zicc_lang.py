"""A small C-like statement language for zic_compiler.py's bodies, compiled to `Context` calls (core.py): zic.c's
functions read close to their C source this way. A function is `zicc_function(signature, body)`:

    zicc_function("name(text: text, count: i64) -> i64 !", "...")     # `!`: fallible

Its callees (the `calls` of spec.function) are the names called in the body that aren't builtins. Each generation
compiles the parsed tree afresh, so no expression node is placed twice.

Statements: `let x = e;`, `x = e;`, `xs[i] = e;` (list set), `push(xs, e);`, `if (e) {..} else {..}` (else-if
chains), `loop L {..}`, `while L (e) {..}`, `for L (init; cond; step) {..}` (init a `let`, step an assignment),
`break L;`, `continue L;` (a `while`/`for` only), `block L {..}`, `yield L e;` (a value block's value), `return e;`,
`fail variant;` / `fail variant(e);`, `match e as x { variant => {..}, .. }` and an expression `e;` (a call whose value
is dropped).

Expressions: C's binary operators (`&&`/`||` short-circuit: an if-else), unary `-` and `!`, `c ? a : b`, int
literals (i64; a suffix `5i32` gives another prim), char literals (`'a'`, `'\\n'`: i64), string literals (`"Jan"`: a
new `list(i8)`), `true`/`false`, locals, parameters, `x.field`, `xs[i]` (list get), calls, `Struct{f: e, ..}`,
`Enum::variant` / `Enum::variant(e)`, `block L {..}` and `match e as x { variant => e, .. }` as values, and the
builtins `len(xs)` (an i64), `newlist(ty)`, `wrap(e, prim)`, `some(option_ty, e)`, `none(option_ty)`, `catch(f(..))`
(the call of the fallible `f` as its result union, unmatched: `match catch(f(x)) as r { ok => {..}, err => {..} }`)
and `context(variant, f(..))` / `context(variant(e), f(..))` (the value of the fallible call, or failing with the error
`variant` when it fails: jiff's `.context(..)` where the cause isn't kept)."""

import re

from . import spec
from .spec import function

_TOKEN = re.compile(
    r"""\s*(?:(?P<int>\d+(?:i8|i16|i32|i64)?)|(?P<char>'(?:\\.|[^\\'])')|(?P<str>"(?:\\.|[^\\"])*")|(?P<name>[A-Za-z_][A-Za-z0-9_]*)"""
    r"""|(?P<op>::|=>|->|&&|\|\||==|!=|<=|>=|<<|>>|[-+*/%<>=!&|^?:;,.(){}\[\]]))"""
)
_ESCAPES = {"n": 10, "t": 9, "r": 13, "f": 12, "v": 11, "0": 0, "\\": 92, "'": 39, '"': 34}


_BINARY = [
    ["||"],
    ["&&"],
    ["|"],
    ["^"],
    ["&"],
    ["==", "!="],
    ["<", "<=", ">", ">="],
    ["<<", ">>"],
    ["+", "-"],
    ["*", "/", "%"],
]


def _tokens(source):
    out = []
    position = 0
    source = re.sub(r"//[^\n]*", "", source)
    while True:
        match = _TOKEN.match(source, position)
        if match is None or match.end() == position:
            assert source[position:].strip() == "", ("zicc_lang: bad input at", source[position : position + 40])
            return out
        position = match.end()
        kind = match.lastgroup
        out.append((kind, match.group(kind)))


class _Parser:
    def __init__(self, source):
        self.tokens = _tokens(source)
        self.index = 0
        self.calls = []

    def peek(self, offset=0):
        return self.tokens[self.index + offset] if self.index + offset < len(self.tokens) else ("eof", None)

    def at(self, value, offset=0):
        token = self.peek(offset)
        return token[0] in ("op", "name") and token[1] == value

    def take(self, value=None):
        token = self.peek()
        assert value is None or (token[0] in ("op", "name") and token[1] == value), (
            "zicc_lang: expected",
            value,
            "got",
            token,
            "near",
            [entry[1] for entry in self.tokens[max(0, self.index - 8) : self.index + 4]],
        )
        self.index += 1
        return token

    def name(self):
        token = self.take()
        assert token[0] == "name", ("zicc_lang: expected a name, got", token)
        return token[1]

    # --- statements ---

    def statements(self):
        out = []
        while not self.at("}") and self.peek()[0] != "eof":
            out.append(self.statement())
        return out

    def block_body(self):
        self.take("{")
        out = self.statements()
        self.take("}")
        return out

    def statement(self):
        if self.at("let"):
            self.take()
            name = self.name()
            self.take("=")
            value = self.expression()
            self.take(";")
            return ("let", name, value)
        if self.at("if"):
            return self.if_statement()
        if self.at("loop"):
            self.take()
            return ("loop", self.name(), self.block_body())
        if self.at("while"):
            self.take()
            label = self.name()
            self.take("(")
            condition = self.expression()
            self.take(")")
            return ("for", label, None, condition, None, self.block_body())
        if self.at("for"):
            self.take()
            label = self.name()
            self.take("(")
            initial = self.statement()
            condition = self.expression()
            self.take(";")
            step = self.simple()
            self.take(")")
            return ("for", label, initial, condition, step, self.block_body())
        if self.at("break") or self.at("continue"):
            kind = self.take()[1]
            label = self.name()
            self.take(";")
            return (kind, label)
        if self.at("block") and self.peek(2)[1] == "{":
            self.take()
            return ("block", self.name(), self.block_body())
        if self.at("yield"):
            self.take()
            label = self.name()
            value = self.expression()
            self.take(";")
            return ("yield", label, value)
        if self.at("return"):
            self.take()
            value = self.expression()
            self.take(";")
            return ("return", value)
        if self.at("fail"):
            self.take()
            variant = self.name()
            payload = None
            if self.at("("):
                self.take()
                payload = self.expression()
                self.take(")")
            self.take(";")
            return ("fail", variant, payload)
        if self.at("match"):
            matched = self.match()
            return ("match_stmt",) + matched[1:]
        statement = self.simple()
        self.take(";")
        return statement

    def simple(self):
        """An assignment, a list set, a push or an expression statement (no `;`)."""
        if self.at("push") and self.at("(", 1):
            self.take()
            self.take("(")
            items = self.expression()
            self.take(",")
            value = self.expression()
            self.take(")")
            return ("push", items, value)
        target = self.expression()
        if self.at("="):
            self.take()
            value = self.expression()
            if target[0] == "var":
                return ("set", target[1], value)
            assert target[0] == "index", ("zicc_lang: bad assignment target", target)
            return ("lset", target[1], target[2], value)
        return ("expr", target)

    def if_statement(self):
        self.take("if")
        self.take("(")
        condition = self.expression()
        self.take(")")
        then = self.block_body()
        else_ = None
        if self.at("else"):
            self.take()
            else_ = [self.if_statement()] if self.at("if") else self.block_body()
        return ("if", condition, then, else_)

    def match(self):
        self.take("match")
        value = self.expression()
        self.take("as")
        bind = self.name()
        self.take("{")
        arms = []
        while not self.at("}"):
            variant = self.name()
            self.take("=>")
            if self.at("{"):
                arms.append((variant, ("stmts", self.block_body())))
            else:
                arms.append((variant, self.expression()))
            if self.at(","):
                self.take()
        self.take("}")
        return ("match", value, bind, arms)

    # --- expressions ---

    def expression(self):
        condition = self.binary(0)
        if self.at("?"):
            self.take()
            if_true = self.expression()
            self.take(":")
            if_false = self.expression()
            return ("cond", condition, if_true, if_false)
        return condition

    def binary(self, level):
        if level == len(_BINARY):
            return self.unary()
        left = self.binary(level + 1)
        while self.peek()[0] == "op" and self.peek()[1] in _BINARY[level]:
            operator = self.take()[1]
            left = ("bin", operator, left, self.binary(level + 1))
        return left

    def unary(self):
        if self.at("-"):
            self.take()
            return ("neg", self.unary())
        if self.at("!"):
            self.take()
            return ("not", self.unary())
        return self.postfix(self.primary())

    def postfix(self, node):
        while True:
            if self.at("."):
                self.take()
                node = ("field", node, self.name())
            elif self.at("["):
                self.take()
                index = self.expression()
                self.take("]")
                node = ("index", node, index)
            else:
                return node

    def arguments(self):
        self.take("(")
        out = []
        while not self.at(")"):
            out.append(self.expression())
            if self.at(","):
                self.take()
        self.take(")")
        return out

    def primary(self):
        kind, text = self.peek()
        if kind == "int":
            self.take()
            match = re.fullmatch(r"(\d+)(i8|i16|i32|i64)?", text)
            return ("int", int(match.group(1)), match.group(2) or "i64")
        if kind == "char":
            self.take()
            body = text[1:-1]
            return ("int", _ESCAPES[body[1]] if body.startswith("\\") else ord(body), "i64")
        if kind == "str":
            self.take()
            out, body, j = [], text[1:-1], 0
            while j < len(body):
                if body[j] == "\\":
                    out.append(_ESCAPES[body[j + 1]])
                    j += 2
                else:
                    out.extend(body[j].encode())
                    j += 1
            return ("str", out)
        if self.at("("):
            self.take()
            node = self.expression()
            self.take(")")
            return node
        if self.at("true") or self.at("false"):
            return ("bool", self.take()[1] == "true")
        if self.at("block"):
            self.take()
            return ("block", self.name(), self.block_body())
        if self.at("match"):
            return self.match()
        name = self.name()
        if self.at("::"):
            self.take()
            variant = self.name()
            payload = self.arguments()[0] if self.at("(") else None
            return ("enum", name, variant, payload)
        if self.at("{") and name in spec.STRUCT_OF:
            self.take()
            fields = {}
            while not self.at("}"):
                field = self.name()
                self.take(":")
                fields[field] = self.expression()
                if self.at(","):
                    self.take()
            self.take("}")
            return ("struct", name, fields)
        if self.at("("):
            if name == "catch":
                (call,) = self.arguments()
                assert call[0] == "call", ("zicc_lang: catch of a non-call", call)
                return ("catch", call[1], call[2])
            if name == "context":
                self.take("(")
                variant = self.name()
                payload = self.arguments()[0] if self.at("(") else None
                self.take(",")
                call = self.expression()
                self.take(")")
                assert call[0] == "call", ("zicc_lang: context of a non-call", call)
                return ("context", variant, payload, call[1], call[2])
            if name in ("newlist", "none"):
                self.take("(")
                type_ = self.name()
                self.take(")")
                return (name, type_)
            if name in ("wrap", "some"):
                self.take("(")
                if name == "wrap":
                    node = self.expression()
                    self.take(",")
                    type_ = self.name()
                else:
                    type_ = self.name()
                    self.take(",")
                    node = self.expression()
                self.take(")")
                return (name, node, type_)
            arguments = self.arguments()
            if name == "len":
                return ("len", arguments[0])
            if name not in self.calls:
                self.calls.append(name)
            return ("call", name, arguments)
        return ("var", name)


class _Generator:
    """Compiles a parsed body with the `Context` `context`."""

    def __init__(self, context, params):
        self.context = context
        self.parameters = params

    def sequence(self, statements):
        return self.context.sequence(*[self.statement(statement) for statement in statements])

    def statement(self, statement):
        context = self.context
        kind = statement[0]
        if kind == "let":
            return context.let(statement[1], self.expression(statement[2]))
        if kind == "set":
            assert statement[1] not in self.parameters, ("zicc_lang: assigning a parameter", statement[1])
            return context.set(context.use(statement[1]), self.expression(statement[2]))
        if kind == "lset":
            return context.list_set(
                self.expression(statement[1]), self.expression(statement[2]), self.expression(statement[3])
            )
        if kind == "push":
            return context.list_push(self.expression(statement[1]), self.expression(statement[2]))
        if kind == "if":
            then = self.sequence(statement[2])
            return context.if_(
                self.expression(statement[1]), then, None if statement[3] is None else self.sequence(statement[3])
            )
        if kind == "loop":
            return context.loop(statement[1], *[self.statement(child) for child in statement[2]])
        if kind == "for":
            _, label, initial, condition, step, body = statement
            inner = [
                context.if_(context.not_(self.expression(condition)), context.break_(label)),
                context.block(label + "__continue", *[self.statement(child) for child in body]),
            ]
            if step is not None:
                inner.append(self.statement(step))
            loop = context.loop(label, *inner)
            return loop if initial is None else context.sequence(self.statement(initial), loop)
        if kind == "break":
            return context.break_(statement[1])
        if kind == "continue":
            return context.break_(statement[1] + "__continue")
        if kind == "block":
            return context.block(statement[1], *[self.statement(child) for child in statement[2]])
        if kind == "yield":
            return context.yield_(statement[1], self.expression(statement[2]))
        if kind == "return":
            return context.return_(self.expression(statement[1]))
        if kind == "fail":
            return context.fail(statement[1], None if statement[2] is None else self.expression(statement[2]))
        if kind == "match_stmt":
            return self.match(statement[1], statement[2], statement[3])
        if kind == "expr":
            return context.let(context.fresh("dropped"), self.expression(statement[1]))
        raise AssertionError(statement)

    def match(self, value, bind, arms):
        out = []
        for variant, arm in arms:
            out.append((variant, self.sequence(arm[1]) if arm[0] == "stmts" else self.expression(arm)))
        return self.context.match(self.expression(value), out, bind=bind)

    def expression(self, node):
        context = self.context
        kind = node[0]
        if kind == "int":
            return context.constant(node[1], node[2])
        if kind == "bool":
            return context.constant(node[1], "bool")
        if kind == "str":
            label, name = context.fresh("string_block"), context.fresh("string")
            pushes = [
                context.list_push(
                    context.use(name), context.constant(byte_value if byte_value < 128 else byte_value - 256, "i8")
                )
                for byte_value in node[1]
            ]
            return context.block(
                label, context.let(name, context.list_new("i8")), *pushes, context.yield_(label, context.use(name))
            )
        if kind == "var":
            return context.parameter(node[1]) if node[1] in self.parameters else context.use(node[1])
        if kind == "field":
            return context.get(self.expression(node[1]), node[2])
        if kind == "index":
            return context.list_get(self.expression(node[1]), self.expression(node[2]))
        if kind == "len":
            return context.list_length(self.expression(node[1]))
        if kind == "newlist":
            return context.list_new(node[1])
        if kind == "none":
            return context.none(node[1])
        if kind == "some":
            return context.some(node[2], self.expression(node[1]))
        if kind == "wrap":
            return context.wrap(self.expression(node[1]), node[2])
        if kind == "neg":
            return context.negate(self.expression(node[1]))
        if kind == "not":
            return context.not_(self.expression(node[1]))
        if kind == "cond":
            return context.if_(self.expression(node[1]), self.expression(node[2]), self.expression(node[3]))
        if kind == "bin":
            operator, left, right = node[1], node[2], node[3]
            if operator == "&&":
                return context.if_(self.expression(left), self.expression(right), context.constant(False, "bool"))
            if operator == "||":
                return context.if_(self.expression(left), context.constant(True, "bool"), self.expression(right))
            operator_function = {
                "|": context.or_,
                "^": context.xor,
                "&": context.and_,
                "==": context.equal,
                "!=": context.not_equal,
                "<": context.less,
                "<=": context.less_or_equal,
                ">": context.greater,
                ">=": context.greater_or_equal,
                "<<": context.shift_left,
                ">>": context.shift_right,
                "+": context.add,
                "-": context.subtract,
                "*": context.multiply,
                "/": context.divide,
                "%": context.remainder,
            }[operator]
            return operator_function(self.expression(left), self.expression(right))
        if kind == "call":
            return context.call(node[1], *[self.expression(argument) for argument in node[2]])
        if kind in ("catch", "context"):
            name, arguments = node[-2], node[-1]
            assert name in context.function.calls and spec.function_named(name).fallible, (context.function.name, name)
            values = [self.expression(argument) for argument in arguments]
            call = context.builder.call(
                context.operation("function_" + name), values[0] if len(values) == 1 else context.builder.tuple(*values)
            )
            if kind == "catch":
                return call
            bound = context.fresh("result")
            failed = context.fail(node[1], None if node[2] is None else self.expression(node[2]))
            return context.match(
                call,
                [
                    ("ok", context.owned_value(context.use(bound), spec.function_named(name).return_type)),
                    ("err", failed),
                ],
                bind=bound,
            )
        if kind == "struct":
            return context.new(node[1], **{field: self.expression(value) for field, value in node[2].items()})
        if kind == "enum":
            return context.enum(node[1], node[2], None if node[3] is None else self.expression(node[3]))
        if kind == "block":
            return context.block(node[1], *[self.statement(statement) for statement in node[2]])
        if kind == "match":
            return self.match(node[1], node[2], node[3])
        raise AssertionError(node)


_SIGNATURE = re.compile(r"\s*(\w+)\((.*)\)\s*->\s*(\w+)\s*(!?)\s*")


def zicc_function(signature, body):
    """Registers the function of `signature` (`name(p: ty, ..) -> ty`, `!` after it: fallible) with the body
    `body` (the language above)."""
    match = _SIGNATURE.fullmatch(signature)
    assert match, signature
    name, parameters_source, return_type, fallible_mark = match.groups()
    parameters = []
    for parameter in [part for part in parameters_source.split(",") if part.strip()]:
        parameter_name, parameter_type = [piece.strip() for piece in parameter.split(":")]
        parameters.append((parameter_name, parameter_type))
    parser = _Parser(body)
    tree = parser.statements()
    assert parser.peek()[0] == "eof", ("zicc_lang: trailing input in", name)
    names = [declared_name for declared_name, _ in parameters]

    def generator(context):
        return _Generator(context, names).sequence(tree)

    function(name, parameters, return_type, fallible=bool(fallible_mark), calls=parser.calls)(generator)
