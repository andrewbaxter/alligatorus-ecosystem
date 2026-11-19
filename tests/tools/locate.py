"""locate.py <atz> <expr id>: prints the ancestors of an expr (variant + string literals nearby) in a built module."""

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path("builders").resolve().parent))
from builders.build import _decompress  # noqa: E402

tree = json.loads(_decompress(sys.argv[1]))
target = int(sys.argv[2])


def collect(x, strs, d=0):
    if d > 3:
        return
    if isinstance(x, dict):
        for k, y in x.items():
            if k == "str" and isinstance(y, str):
                strs.append(y)
            collect(y, strs, d + 1)
    elif isinstance(x, list):
        for y in x:
            collect(y, strs, d + 1)


def walk(node, path):
    if isinstance(node, dict):
        if node.get("id") == target:
            for i, (v, strs) in enumerate(path[-12:]):
                print("  " * i, v, strs[:4])
            print("  " * 12, "HIT", json.dumps(node)[:300])
            return True
        var = node.get("variant")
        label = next(iter(var)) if isinstance(var, dict) else (var if isinstance(var, str) else "")
        strs = []
        if label:
            collect(var, strs)
        for y in node.values():
            if walk(y, path + ([(label, strs)] if label else [])):
                return True
    elif isinstance(node, list):
        for y in node:
            if walk(y, path):
                return True
    return False


walk(tree, [])
