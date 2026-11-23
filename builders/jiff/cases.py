"""The jiff test cases, every area's (spec.AREAS) in order. The oracle (oracle.py) evaluates each over the real
crate; the expected results are expected.json, in case order."""

from . import spec

CASES = [case for area in spec.AREAS for case in area.CASES]
