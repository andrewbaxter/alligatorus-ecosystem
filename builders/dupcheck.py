"""Duplicate functions across the builders: every top-level function (and method) whose normalised token sequence
(AST node kinds and constants; names and docstrings erased) matches another's at `THRESHOLD` or above
(difflib's ratio) is reported with its twin, so a helper copied between targets or libraries is moved to a shared
module instead. `python3 -m builders --check` runs it; `python3 -m builders --dups` prints the report alone.

    python3 -m builders.dupcheck   (the report, exit 1 when there are pairs)
"""

import ast
import difflib
import pathlib
import sys

THRESHOLD = 0.85
# Functions shorter than this (in tokens) are too small to be duplicates worth a shared helper.
MIN_TOKENS = 40
ROOT = pathlib.Path(__file__).resolve().parent


def _tokens(node):
    out = []

    def walk(n):
        if isinstance(n, ast.Constant):
            out.append(repr(n.value))
            return
        if isinstance(n, (ast.Name, ast.arg)):
            out.append("N")
            return
        if isinstance(n, ast.Attribute):
            walk(n.value)
            out.append("." + n.attr)
            return
        out.append(type(n).__name__)
        for child in ast.iter_child_nodes(n):
            walk(child)

    body = node.body
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(getattr(body[0], "value", None), ast.Constant)
    ):
        body = body[1:]
    for stmt in body:
        walk(stmt)
    return out


def functions():
    """(path, name, tokens, span) for every function in the builders; `span` is its line range, so a function and
    one nested in it (whose tokens are a subsequence of its own) are never paired."""
    found = []
    for path in sorted(ROOT.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(), str(path))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                toks = _tokens(node)
                if len(toks) >= MIN_TOKENS:
                    found.append(
                        (
                            path.relative_to(ROOT),
                            node.name,
                            toks,
                            (node.lineno, node.end_lineno),
                        )
                    )
    return found


def _nested(a, b):
    """Whether the functions `a` and `b` (same file) are one inside the other."""
    (pa, _, _, (sa, ea)), (pb, _, _, (sb, eb)) = a, b
    return pa == pb and (sa <= sb <= ea or sb <= sa <= eb)


def pairs(found):
    """The (a, b, ratio) pairs at or above the threshold, each function paired with its closest twin only."""
    out = []
    by_len = sorted(found, key=lambda f: len(f[2]))
    for i, fa in enumerate(by_len):
        pa, na, ta, _ = fa
        best = None
        for fb in by_len[i + 1 :]:
            pb, nb, tb, _ = fb
            if len(tb) > len(ta) / THRESHOLD:
                break
            if (pa == pb and na == nb) or _nested(fa, fb):
                continue
            # the two cheap upper bounds first: most pairs fall below the threshold there
            m = difflib.SequenceMatcher(None, ta, tb, autojunk=False)
            if m.real_quick_ratio() < THRESHOLD or m.quick_ratio() < THRESHOLD:
                continue
            ratio = m.ratio()
            if ratio >= THRESHOLD and (best is None or ratio > best[2]):
                best = (f"{pa}:{na}", f"{pb}:{nb}", ratio)
        if best is not None:
            out.append(best)
    return out


def main():
    found = pairs(functions())
    for a, b, ratio in sorted(found, key=lambda t: -t[2]):
        print(f"duplicate ({ratio:.2f}): {a} ~ {b}")
    if found:
        print(
            f"{len(found)} duplicate function pair(s) in the builders", file=sys.stderr
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
