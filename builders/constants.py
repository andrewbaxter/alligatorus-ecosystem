"""Module constants: a type a module uses in many places is bound once and read by name.

A builder writes a constant where its expression would go: `ModuleBuilder.call` makes one of every builtin type
constructor applied to builtin types (`builtins.types.eresult(builtins.types.code_value)` is the constant
`type_eresult_code_value`), and `ModuleBuilder.constant(name, make)` any other. The marker it returns is resolved once
the whole module is built, when every use and the stage it is at are known:

- the constant is bound (`let name = make()`) in the outermost block whose bindings the use sees: the module's top
  level, or a block a `lower` evaluates (`lower(seq(...))`, one stage below it). A block's bindings are seen from
  inside it, through stages above it and `lower`s back, never from code evaluated below its stage (a `lower` going
  below it runs before the block does);
- the binding goes right before the first statement of that block holding a use (`make()` reads only builtins,
  other constants and bindings made before it);
- each use reads the binding through as many `lower`s as stages it is above the block (a use in a body staged one
  level up is `lower(name)`).

A use no block reaches, and one inside a `graft` (code spliced from the stage below), is the expression itself.

A module definition (`ModuleBuilder.definition(name, make)`, a host function the module's helpers call) is placed the
same way: the statements `make()` (binding `name`) go before the first statement of the block using it. A block
code at two stages uses (the stages a `lower` block and the module's top level run at) defines it in the `lower` block,
which returns it, and binds the returned value in the other block (`ModuleBuilder.definition_provided`): the uses after
that statement read the binding.
"""

from . import fails

CONSTANT = "__constant"
PROVIDED = "__definition_provided"


def _is_node(expression):
    return (
        isinstance(expression, dict)
        and set(expression.keys()) == {"id", "variant"}
        and isinstance(expression["variant"], dict)
    )


def _kind(node):
    ((kind, payload),) = node["variant"].items()
    return kind, payload


class _Block:
    """A block constants are bound in: its stage relative to the module, the blocks around it (as seen from it), the
    constants bound in it and the definitions to put before each of its statements (`index -> [let]`)."""

    def __init__(self, level, outer):
        self.level = level
        self.outer = outer
        self.bound = set()
        self.definitions = {}
        self.statement = 0


class Resolver:
    def __init__(self, builder):
        self.builder = builder
        self.module_builder = builder.module_builder

    def _use(self, name, level, blocks, in_graft):
        reachable = [block for block, lowest in blocks if lowest >= block.level]
        defined = name in self.module_builder.definitions
        if in_graft or not reachable:
            if defined:
                raise AssertionError("builders: no block of the module reaches the use of " + name)
            return self.walk(self.module_builder.constants[name](), level, blocks, in_graft)
        block = reachable[0]
        if name not in block.bound:
            block.bound.add(name)
            # Its own constants are bound first (they precede it in the block).
            inner = block.outer + [(block, block.level)]
            if defined:
                # Built now, its failures resolved as the module's were (fails.py).
                made = fails.Resolver(self.builder).walk(self.module_builder.definitions[name](), None)
                statements = self.walk(made, block.level, inner, False)
            else:
                value = self.walk(self.module_builder.constants[name](), block.level, inner, False)
                statements = [self.builder.let(name, value)]
            block.definitions.setdefault(block.statement, []).extend(statements)
        expression = self.builder.use(name)
        for _ in range(level - block.level):
            expression = self.builder.lower(expression)
        return expression

    def _block(self, statements, level, blocks):
        block = _Block(level, blocks)
        inner = blocks + [(block, level)]
        resolved = []
        for index, statement in enumerate(statements):
            block.statement = index
            if _is_node(statement) and _kind(statement)[0] == PROVIDED:
                provided = _kind(statement)[1]
                name = provided["name"]
                if name in block.bound:
                    raise AssertionError("builders: " + name + " is used before the statement providing it")
                block.bound.add(name)
                value = self.walk(provided["value"], level, inner, False)
                resolved.append(self.builder.let(name, value))
                continue
            resolved.append(self.walk(statement, level, inner, False))
        out = []
        for index, statement in enumerate(resolved):
            out.extend(block.definitions.get(index, []))
            out.append(statement)
        return out

    @staticmethod
    def _at(blocks, level):
        """`blocks` with the code at `level` on the path from each to here."""
        return [(block, min(lowest, level)) for block, lowest in blocks]

    def walk(self, expression, level, blocks, in_graft):
        if isinstance(expression, list):
            return [self.walk(element, level, blocks, in_graft) for element in expression]
        if not _is_node(expression):
            if isinstance(expression, dict):
                return {key: self.walk(value, level, blocks, in_graft) for key, value in expression.items()}
            return expression
        kind, payload = _kind(expression)
        if kind == CONSTANT:
            return self._use(payload, level, blocks, in_graft)
        if kind == "stage":
            return {"id": expression["id"], "variant": {"stage": self.walk(payload, level + 1, blocks, in_graft)}}
        if kind == "lower":
            below = self._at(blocks, level - 1)
            if _is_node(payload) and _kind(payload)[0] == "seq" and not in_graft:
                statements = self._block(_kind(payload)[1], level - 1, below)
                inner = {"id": payload["id"], "variant": {"seq": statements}}
                return {"id": expression["id"], "variant": {"lower": inner}}
            return {"id": expression["id"], "variant": {"lower": self.walk(payload, level - 1, below, in_graft)}}
        if kind == "graft":
            below = self._at(blocks, level - 1)
            return {"id": expression["id"], "variant": {"graft": self.walk(payload, level - 1, below, True)}}
        return {"id": expression["id"], "variant": {kind: self.walk(payload, level, blocks, in_graft)}}


def resolve(builder, exprs):
    if not builder.module_builder.constants and not builder.module_builder.definitions:
        return exprs
    return Resolver(builder)._block(exprs, 0, [])


# The builtin type constructors whose applications to builtin types are module constants, and the builtin namespaces
# of the types they apply to.
_CONSTRUCTORS = {"eresult", "option", "list", "map"}
_NAMESPACES = {"types"}


def builtin_path(node):
    """The path of the builtin `node` reads (`builtins.types.int` -> ["types", "int"]), else None."""
    path = []
    while _is_node(node) and _kind(node)[0] == "field":
        payload = _kind(node)[1]
        key = payload["key"]
        if not (_is_node(key) and _kind(key)[0] == "literal" and "str" in _kind(key)[1]):
            return None
        path.append(_kind(key)[1]["str"])
        node = payload["base"]
    if not (_is_node(node) and _kind(node)[0] == "scope_use"):
        return None
    use = _kind(node)[1]
    if not (_is_node(use) and _kind(use)[0] == "literal" and _kind(use)[1].get("str") == "builtins"):
        return None
    return list(reversed(path))


def type_name(node):
    """The constant name of the builtin type expression `node` (a builtin type, a constant, or a tuple of them as a
    constructor's argument), else None."""
    if not _is_node(node):
        return None
    kind, payload = _kind(node)
    if kind == CONSTANT:
        return payload[len("type_") :] if payload.startswith("type_") else None
    if kind == "lower":
        # a builtin is the same at every stage: a lowered one names the constant the builtin itself does
        path = builtin_path(payload)
        if path is None or len(path) != 2 or path[0] not in _NAMESPACES:
            return None
        return type_name(payload)
    if kind == "tuple":
        names = [type_name(element) for element in payload]
        if None in names:
            return None
        return "_".join(names) if names else "tuple"
    path = builtin_path(node)
    if path is None or len(path) != 2 or path[0] not in _NAMESPACES:
        return None
    return path[1] if path[0] == "types" else "eval_" + path[1]


def stage_free(node):
    """The builtin type expression `node` (one `type_name` names) with each lowered builtin read as the builtin
    itself: a builtin is the same at every stage, so the constant's expression is that of the module's top level."""
    if not _is_node(node):
        return node
    kind, payload = _kind(node)
    if kind == "lower":
        return payload
    if kind == "tuple":
        return {"id": node["id"], "variant": {"tuple": [stage_free(element) for element in payload]}}
    return node


def constructor_name(function, argument):
    """The constant name of `function(argument)` when it is a builtin type constructor applied to builtin types, else
    None."""
    path = builtin_path(function)
    if path is None or len(path) != 2 or path[0] != "types" or path[1] not in _CONSTRUCTORS:
        return None
    argument_name = type_name(argument)
    if argument_name is None:
        return None
    return "type_" + path[1] + "_" + argument_name
