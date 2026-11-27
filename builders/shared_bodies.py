"""Shared method bodies: a method body two implementations of a module spell the same is bound once and read by name.

`SourceBuilder.implement_interface` stages each method body of an implementation record and notes the stage's id with
the method's key (`ModuleBuilder.method_stages`). Once the module is built (failures resolved), every body staged by
two or more implementations becomes the module constant `method_<key>` (`method_<key>_<n>` for the nth different body
of one key, in module order), bound once (constants.py) and read by name in each record. A body used once stays where
it is.
"""


def _is_node(value):
    return isinstance(value, dict) and set(value.keys()) == {"id", "variant"} and isinstance(value["variant"], dict)


def _shape(value):
    """`value` without its ids: what two spellings of one expression share."""
    if isinstance(value, list):
        return tuple(_shape(element) for element in value)
    if _is_node(value):
        return _shape(value["variant"])
    if isinstance(value, dict):
        return tuple(sorted((key, _shape(element)) for key, element in value.items()))
    return value


def resolve(builder, exprs):
    module_builder = builder.module_builder
    stages = module_builder.method_stages
    if not stages:
        return exprs
    counts = {}
    order = []
    # The key of each candidate by its id, computed once.
    keys = {}

    def count(value):
        if isinstance(value, list):
            for element in value:
                count(element)
            return
        if not isinstance(value, dict):
            return
        if _is_node(value) and value["id"] in stages:
            key = (stages[value["id"]], _shape(value))
            keys[value["id"]] = key
            if key not in counts:
                counts[key] = [0, value]
                order.append(key)
            counts[key][0] += 1
        for element in value.values():
            count(element)

    count(exprs)
    names = {}
    variants = {}
    for key in order:
        if counts[key][0] < 2:
            continue
        method_key = key[0]
        variants[method_key] = variants.get(method_key, 0) + 1
        name = "method_" + method_key + ("" if variants[method_key] == 1 else "_" + str(variants[method_key]))
        if name in module_builder.definitions:
            raise AssertionError("builders: a shared method body is named as a module definition: " + name)
        names[key] = name

    def replace(value):
        if isinstance(value, list):
            return [replace(element) for element in value]
        if not isinstance(value, dict):
            return value
        if _is_node(value) and value["id"] in stages:
            key = keys[value["id"]]
            if key in names:
                first = counts[key][1]
                return module_builder.constant(names[key], _maker(module_builder, first))
        return {name: replace(element) for name, element in value.items()}

    return replace(exprs)


def _maker(module_builder, node):
    return lambda: module_builder.copy(node)
