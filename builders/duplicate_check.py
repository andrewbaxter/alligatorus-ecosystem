"""Duplicate functions across the builders: every top-level function (and method) whose normalised token sequence
(AST node kinds and constants; names and docstrings erased) matches another's at `THRESHOLD` or above
(difflib's ratio) is reported with its twin, so a helper copied between targets or libraries is moved to a shared
module instead. `python3 -m builders --check` runs it; `python3 -m builders --dups` prints the report alone.

    python3 -m builders.duplicate_check   (the report, exit 1 when there are pairs)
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

    def walk(current):
        if isinstance(current, ast.Constant):
            out.append(repr(current.value))
            return
        if isinstance(current, (ast.Name, ast.arg)):
            out.append("N")
            return
        if isinstance(current, ast.Attribute):
            walk(current.value)
            out.append("." + current.attr)
            return
        out.append(type(current).__name__)
        for child in ast.iter_child_nodes(current):
            walk(child)

    body = node.body
    if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant):
        body = body[1:]
    for statement in body:
        walk(statement)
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
                tokens = _tokens(node)
                if len(tokens) >= MIN_TOKENS:
                    found.append(
                        (
                            path.relative_to(ROOT),
                            node.name,
                            tokens,
                            (node.lineno, node.end_lineno),
                        )
                    )
    return found


def _nested(first, second):
    """Whether the functions `first` and `second` (same file) are one inside the other."""
    (first_path, _, _, (first_start, first_end)), (second_path, _, _, (second_start, second_end)) = first, second
    return first_path == second_path and (
        first_start <= second_start <= first_end or second_start <= first_start <= second_end
    )


def pairs(found):
    """The (first, second, ratio) pairs at or above the threshold, each function paired with its closest twin only."""
    out = []
    by_length = sorted(found, key=lambda function: len(function[2]))
    for i, first in enumerate(by_length):
        first_path, first_name, first_tokens, _ = first
        best = None
        for second in by_length[i + 1 :]:
            second_path, second_name, second_tokens, _ = second
            if len(second_tokens) > len(first_tokens) / THRESHOLD:
                break
            if (first_path == second_path and first_name == second_name) or _nested(first, second):
                continue
            # the two cheap upper bounds first: most pairs fall below the threshold there
            matcher = difflib.SequenceMatcher(None, first_tokens, second_tokens, autojunk=False)
            if matcher.real_quick_ratio() < THRESHOLD or matcher.quick_ratio() < THRESHOLD:
                continue
            ratio = matcher.ratio()
            if ratio >= THRESHOLD and (best is None or ratio > best[2]):
                best = (f"{first_path}:{first_name}", f"{second_path}:{second_name}", ratio)
        if best is not None:
            out.append(best)
    return out


def main():
    found = pairs(functions())
    for first, second, ratio in sorted(found, key=lambda pair: -pair[2]):
        print(f"duplicate ({ratio:.2f}): {first} ~ {second}")
    if found:
        print(f"{len(found)} duplicate function pair(s) in the builders", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
