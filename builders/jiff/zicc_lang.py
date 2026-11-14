"""A small C-like statement language for zic_compiler.py's bodies, compiled to `Ctx` calls (core.py): zic.c's
functions read close to their C source this way. A function is `zfn(signature, body)`:

    zfn("name(a: text, n: i64) -> i64 !", "...")     # `!`: fallible

Its callees (the `calls` of spec.fn) are the names called in the body that aren't builtins. Each generation compiles
the parsed tree afresh, so no expression node is placed twice.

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
and `ctx(variant, f(..))` / `ctx(variant(e), f(..))` (the value of the fallible call, or failing with the error
`variant` when it fails: jiff's `.context(..)` where the cause isn't kept)."""

import re

from . import spec
from .spec import fn

_TOKEN = re.compile(
    r"""\s*(?:(?P<int>\d+(?:i8|i16|i32|i64)?)|(?P<char>'(?:\\.|[^\\'])')|(?P<str>"(?:\\.|[^\\"])*")|(?P<name>[A-Za-z_][A-Za-z0-9_]*)"""
    r"""|(?P<op>::|=>|->|&&|\|\||==|!=|<=|>=|<<|>>|[-+*/%<>=!&|^?:;,.(){}\[\]]))"""
)
_ESCAPES = {"n": 10, "t": 9, "r": 13, "f": 12, "v": 11, "0": 0, "\\": 92, "'": 39, '"': 34}

BUILTINS = {"len", "newlist", "wrap", "some", "none", "push", "catch", "ctx"}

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


def _tokens(src):
    out = []
    pos = 0
    src = re.sub(r"//[^\n]*", "", src)
    while True:
        m = _TOKEN.match(src, pos)
        if m is None or m.end() == pos:
            assert src[pos:].strip() == "", ("zicc_lang: bad input at", src[pos : pos + 40])
            return out
        pos = m.end()
        kind = m.lastgroup
        out.append((kind, m.group(kind)))


class _Parser:
    def __init__(self, src):
        self.toks = _tokens(src)
        self.i = 0
        self.calls = []

    def peek(self, k=0):
        return self.toks[self.i + k] if self.i + k < len(self.toks) else ("eof", None)

    def at(self, value, k=0):
        t = self.peek(k)
        return t[0] in ("op", "name") and t[1] == value

    def take(self, value=None):
        t = self.peek()
        assert value is None or (t[0] in ("op", "name") and t[1] == value), (
            "zicc_lang: expected",
            value,
            "got",
            t,
            "near",
            [x[1] for x in self.toks[max(0, self.i - 8) : self.i + 4]],
        )
        self.i += 1
        return t

    def name(self):
        t = self.take()
        assert t[0] == "name", ("zicc_lang: expected a name, got", t)
        return t[1]

    # --- statements ---

    def stmts(self):
        out = []
        while not self.at("}") and self.peek()[0] != "eof":
            out.append(self.stmt())
        return out

    def block_body(self):
        self.take("{")
        out = self.stmts()
        self.take("}")
        return out

    def stmt(self):
        if self.at("let"):
            self.take()
            name = self.name()
            self.take("=")
            value = self.expr()
            self.take(";")
            return ("let", name, value)
        if self.at("if"):
            return self.if_stmt()
        if self.at("loop"):
            self.take()
            return ("loop", self.name(), self.block_body())
        if self.at("while"):
            self.take()
            label = self.name()
            self.take("(")
            cond = self.expr()
            self.take(")")
            return ("for", label, None, cond, None, self.block_body())
        if self.at("for"):
            self.take()
            label = self.name()
            self.take("(")
            init = self.stmt()
            cond = self.expr()
            self.take(";")
            step = self.simple()
            self.take(")")
            return ("for", label, init, cond, step, self.block_body())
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
            value = self.expr()
            self.take(";")
            return ("yield", label, value)
        if self.at("return"):
            self.take()
            value = self.expr()
            self.take(";")
            return ("return", value)
        if self.at("fail"):
            self.take()
            variant = self.name()
            payload = None
            if self.at("("):
                self.take()
                payload = self.expr()
                self.take(")")
            self.take(";")
            return ("fail", variant, payload)
        if self.at("match"):
            m = self.match()
            return ("match_stmt",) + m[1:]
        s = self.simple()
        self.take(";")
        return s

    def simple(self):
        """An assignment, a list set, a push or an expression statement (no `;`)."""
        if self.at("push") and self.at("(", 1):
            self.take()
            self.take("(")
            xs = self.expr()
            self.take(",")
            value = self.expr()
            self.take(")")
            return ("push", xs, value)
        target = self.expr()
        if self.at("="):
            self.take()
            value = self.expr()
            if target[0] == "var":
                return ("set", target[1], value)
            assert target[0] == "index", ("zicc_lang: bad assignment target", target)
            return ("lset", target[1], target[2], value)
        return ("expr", target)

    def if_stmt(self):
        self.take("if")
        self.take("(")
        cond = self.expr()
        self.take(")")
        then = self.block_body()
        else_ = None
        if self.at("else"):
            self.take()
            else_ = [self.if_stmt()] if self.at("if") else self.block_body()
        return ("if", cond, then, else_)

    def match(self):
        self.take("match")
        value = self.expr()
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
                arms.append((variant, self.expr()))
            if self.at(","):
                self.take()
        self.take("}")
        return ("match", value, bind, arms)

    # --- expressions ---

    def expr(self):
        cond = self.binary(0)
        if self.at("?"):
            self.take()
            a = self.expr()
            self.take(":")
            b = self.expr()
            return ("cond", cond, a, b)
        return cond

    def binary(self, level):
        if level == len(_BINARY):
            return self.unary()
        left = self.binary(level + 1)
        while self.peek()[0] == "op" and self.peek()[1] in _BINARY[level]:
            op = self.take()[1]
            left = ("bin", op, left, self.binary(level + 1))
        return left

    def unary(self):
        if self.at("-"):
            self.take()
            return ("neg", self.unary())
        if self.at("!"):
            self.take()
            return ("not", self.unary())
        return self.postfix(self.primary())

    def postfix(self, x):
        while True:
            if self.at("."):
                self.take()
                x = ("field", x, self.name())
            elif self.at("["):
                self.take()
                i = self.expr()
                self.take("]")
                x = ("index", x, i)
            else:
                return x

    def args(self):
        self.take("(")
        out = []
        while not self.at(")"):
            out.append(self.expr())
            if self.at(","):
                self.take()
        self.take(")")
        return out

    def primary(self):
        kind, text = self.peek()
        if kind == "int":
            self.take()
            m = re.fullmatch(r"(\d+)(i8|i16|i32|i64)?", text)
            return ("int", int(m.group(1)), m.group(2) or "i64")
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
            x = self.expr()
            self.take(")")
            return x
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
            payload = self.args()[0] if self.at("(") else None
            return ("enum", name, variant, payload)
        if self.at("{") and name in [s.name for s in spec.STRUCTS]:
            self.take()
            fields = {}
            while not self.at("}"):
                f = self.name()
                self.take(":")
                fields[f] = self.expr()
                if self.at(","):
                    self.take()
            self.take("}")
            return ("struct", name, fields)
        if self.at("("):
            if name == "catch":
                (call,) = self.args()
                assert call[0] == "call", ("zicc_lang: catch of a non-call", call)
                return ("catch", call[1], call[2])
            if name == "ctx":
                self.take("(")
                variant = self.name()
                payload = self.args()[0] if self.at("(") else None
                self.take(",")
                call = self.expr()
                self.take(")")
                assert call[0] == "call", ("zicc_lang: ctx of a non-call", call)
                return ("ctx", variant, payload, call[1], call[2])
            if name in ("newlist", "none"):
                self.take("(")
                ty = self.name()
                self.take(")")
                return (name, ty)
            if name in ("wrap", "some"):
                self.take("(")
                if name == "wrap":
                    x = self.expr()
                    self.take(",")
                    ty = self.name()
                else:
                    ty = self.name()
                    self.take(",")
                    x = self.expr()
                self.take(")")
                return (name, x, ty)
            args = self.args()
            if name == "len":
                return ("len", args[0])
            if name not in self.calls:
                self.calls.append(name)
            return ("call", name, args)
        return ("var", name)


class _Gen:
    """Compiles a parsed body with the `Ctx` `c`."""

    def __init__(self, c, params):
        self.c = c
        self.params = params

    def seq(self, stmts):
        return self.c.seq(*[self.stmt(s) for s in stmts])

    def stmt(self, s):
        c = self.c
        k = s[0]
        if k == "let":
            return c.let(s[1], self.expr(s[2]))
        if k == "set":
            assert s[1] not in self.params, ("zicc_lang: assigning a parameter", s[1])
            return c.set(c.v(s[1]), self.expr(s[2]))
        if k == "lset":
            return c.list_set(self.expr(s[1]), self.expr(s[2]), self.expr(s[3]))
        if k == "push":
            return c.list_push(self.expr(s[1]), self.expr(s[2]))
        if k == "if":
            then = self.seq(s[2])
            return c.if_(self.expr(s[1]), then, None if s[3] is None else self.seq(s[3]))
        if k == "loop":
            return c.loop(s[1], *[self.stmt(x) for x in s[2]])
        if k == "for":
            _, label, init, cond, step, body = s
            inner = [
                c.if_(c.not_(self.expr(cond)), c.brk(label)),
                c.block(label + "__c", *[self.stmt(x) for x in body]),
            ]
            if step is not None:
                inner.append(self.stmt(step))
            loop = c.loop(label, *inner)
            return loop if init is None else c.seq(self.stmt(init), loop)
        if k == "break":
            return c.brk(s[1])
        if k == "continue":
            return c.brk(s[1] + "__c")
        if k == "block":
            return c.block(s[1], *[self.stmt(x) for x in s[2]])
        if k == "yield":
            return c.yield_(s[1], self.expr(s[2]))
        if k == "return":
            return c.ret(self.expr(s[1]))
        if k == "fail":
            return c.fail(s[1], None if s[2] is None else self.expr(s[2]))
        if k == "match_stmt":
            return self.match(s[1], s[2], s[3])
        if k == "expr":
            return c.let(c.fresh("x"), self.expr(s[1]))
        raise AssertionError(s)

    def match(self, value, bind, arms):
        out = []
        for variant, arm in arms:
            out.append((variant, self.seq(arm[1]) if arm[0] == "stmts" else self.expr(arm)))
        return self.c.match(self.expr(value), out, bind=bind)

    def expr(self, x):
        c = self.c
        k = x[0]
        if k == "int":
            return c.k(x[1], x[2])
        if k == "bool":
            return c.k(x[1], "bool")
        if k == "str":
            label, name = c.fresh("s"), c.fresh("s")
            pushes = [c.list_push(c.v(name), c.k(b if b < 128 else b - 256, "i8")) for b in x[1]]
            return c.block(label, c.let(name, c.list_new("i8")), *pushes, c.yield_(label, c.v(name)))
        if k == "var":
            return c.p(x[1]) if x[1] in self.params else c.v(x[1])
        if k == "field":
            return c.get(self.expr(x[1]), x[2])
        if k == "index":
            return c.list_get(self.expr(x[1]), self.expr(x[2]))
        if k == "len":
            return c.list_len(self.expr(x[1]))
        if k == "newlist":
            return c.list_new(x[1])
        if k == "none":
            return c.none(x[1])
        if k == "some":
            return c.some(x[2], self.expr(x[1]))
        if k == "wrap":
            return c.wrap(self.expr(x[1]), x[2])
        if k == "neg":
            return c.neg(self.expr(x[1]))
        if k == "not":
            return c.not_(self.expr(x[1]))
        if k == "cond":
            return c.if_(self.expr(x[1]), self.expr(x[2]), self.expr(x[3]))
        if k == "bin":
            op, a, b = x[1], x[2], x[3]
            if op == "&&":
                return c.if_(self.expr(a), self.expr(b), c.k(False, "bool"))
            if op == "||":
                return c.if_(self.expr(a), c.k(True, "bool"), self.expr(b))
            f = {
                "|": c.or_,
                "^": c.xor,
                "&": c.and_,
                "==": c.eq,
                "!=": c.ne,
                "<": c.lt,
                "<=": c.le,
                ">": c.gt,
                ">=": c.ge,
                "<<": c.shl,
                ">>": c.shr,
                "+": c.add,
                "-": c.sub,
                "*": c.mul,
                "/": c.div,
                "%": c.rem,
            }[op]
            return f(self.expr(a), self.expr(b))
        if k == "call":
            return c.call(x[1], *[self.expr(a) for a in x[2]])
        if k in ("catch", "ctx"):
            name, args = x[-2], x[-1]
            assert name in c.f.calls and spec.fn_named(name).fallible, (c.f.name, name)
            values = [self.expr(a) for a in args]
            call = c.e.call(c.op("f_" + name), values[0] if len(values) == 1 else c.e.tup(*values))
            if k == "catch":
                return call
            m = c.fresh("ctx")
            failed = c.fail(x[1], None if x[2] is None else self.expr(x[2]))
            return c.match(call, [("ok", c.v(m)), ("err", failed)], bind=m)
        if k == "struct":
            return c.new(x[1], **{n: self.expr(v) for n, v in x[2].items()})
        if k == "enum":
            return c.enum(x[1], x[2], None if x[3] is None else self.expr(x[3]))
        if k == "block":
            return c.block(x[1], *[self.stmt(s) for s in x[2]])
        if k == "match":
            return self.match(x[1], x[2], x[3])
        raise AssertionError(x)


_SIG = re.compile(r"\s*(\w+)\((.*)\)\s*->\s*(\w+)\s*(!?)\s*")


def zfn(signature, body):
    """Registers the function of `signature` (`name(p: ty, ..) -> ty`, `!` after it: fallible) with the body
    `body` (the language above)."""
    m = _SIG.fullmatch(signature)
    assert m, signature
    name, params_src, ret, bang = m.groups()
    params = []
    for p in [p for p in params_src.split(",") if p.strip()]:
        pname, pty = [x.strip() for x in p.split(":")]
        params.append((pname, pty))
    parser = _Parser(body)
    tree = parser.stmts()
    assert parser.peek()[0] == "eof", ("zicc_lang: trailing input in", name)
    names = [n for n, _ in params]

    def gen(c):
        return _Gen(c, names).seq(tree)

    fn(name, params, ret, fallible=bool(bang), calls=parser.calls)(gen)
