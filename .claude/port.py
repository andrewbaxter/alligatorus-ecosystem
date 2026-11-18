"""Mechanical WAT -> llvm renames for editor component builders (comps-1). Usage: python3 .claude/port.py FILE..."""
import re
import sys

SUBS = [
    (r"\bk\.dcall\(", "k.call("),
    (r"\bk\.ifelse\(", "k.if_else("),
    (r"\bk\.elem\(", "k.at("),
    (r"\bk\.band\(", "k.and_("),
    (r"\bk\.bor\(", "k.or_("),
    (r"\bk\.sempty\(\)", 'k.sconst("t_empty")'),
    (r'\bk\.some\(\s*"([A-Za-z0-9_]+)",\s*', r'k.call("\1_some", '),
    (r'\bk\.none\(\s*"([A-Za-z0-9_]+)"\s*\)', r'k.call("\1_none")'),
    (r'e\.v\("wasm"\)', 'e.v("llvm")'),
    (r'"([a-z0-9-]+)-wasm\.atz"', r'"\1-llvm.atz"'),
    (r"\bclosure_wasm\.FILE\b", "closure_wasm.FILES[LLVM]"),
    (r"\biface_wasm\.FILE\b", "iface_wasm.FILES[LLVM]"),
    (r"\bmath_wasm\.FILE\b", "math_llvm.FILE"),
    (r"from \.\.wasm import math_wasm", "from ..wasm import math_llvm"),
    (r"from \.\.wasm\.kit import Kit, library", "from ..llvm.kit import Kit\nfrom ..wasm.kit import library"),
    (r"from \.\.wasm\.kit import Kit\b", "from ..llvm.kit import Kit"),
    (r"\(wat target;", "(llvm target;"),
    (r"webidl-wasm\.atz", "webidl-llvm.atz"),
    (r"iface-wasm\.atz", "iface-llvm.atz"),
    (r"closure-wasm\.atz", "closure-llvm.atz"),
]

for path in sys.argv[1:]:
    s = open(path).read()
    for a, b in SUBS:
        s = re.sub(a, b, s)
    open(path, "w").write(s)
    left = [l for l in s.splitlines() if "wasm" in l]
    print(path, "remaining wasm mentions:", len(left))
    for l in left:
        print("   ", l.strip()[:140])
