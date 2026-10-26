"""editor-strokes.py OUT.json [EXTRA.json]: tests/verify/browser.mjs events drawing two pen strokes (an S curve and a
crossing line, pressure rising and falling, tilted) on an editor's drawing area, then EXTRA's steps."""

import json
import math
import sys

TARGET = ".ed_canvas canvas:nth-of-type(3)"


def stroke(steps, points, tilt):
    n = len(points)
    for i, (x, y) in enumerate(points):
        kind = "pointerdown" if i == 0 else ("pointerup" if i == n - 1 else "pointermove")
        pressure = 0.2 + 0.8 * math.sin(math.pi * i / (n - 1))
        steps.append(
            {
                "pointer": {
                    "type": kind,
                    "target": TARGET,
                    "x": x,
                    "y": y,
                    "pressure": pressure,
                    "tiltX": tilt,
                    "tiltY": -tilt / 2,
                }
            }
        )


steps = []
stroke(steps, [(150 + 250 * i / 40, 150 + 60 * math.sin(i / 40 * 2 * math.pi)) for i in range(41)], 20)
stroke(steps, [(260 + 20 * math.sin(i / 30 * math.pi), 60 + 300 * i / 30) for i in range(31)], -30)
if len(sys.argv) > 2:
    steps += json.load(open(sys.argv[2]))
json.dump(steps, open(sys.argv[1], "w"))
