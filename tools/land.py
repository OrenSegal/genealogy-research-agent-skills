#!/usr/bin/env python3
"""Rebuild skills/family-lines/scripts/land.json, the outline under the map of the family page.
Input: ne_50m_land.geojson from Natural Earth (public domain).  python3 tools/land.py FILE"""
import json, sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "skills" / "family-lines" / "scripts" / "land.json"


def thin(points, slack):
    """Douglas-Peucker: drop points that lie closer than slack to the line without them."""
    keep, stack = {0, len(points) - 1}, [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (x0, y0), (x1, y1) = points[a], points[b]
        dx, dy = x1 - x0, y1 - y0
        size = dx * dx + dy * dy
        best, at = 0, None
        for i in range(a + 1, b):
            x, y = points[i]
            t = max(0, min(1, ((x - x0) * dx + (y - y0) * dy) / size)) if size else 0
            d = (x - x0 - t * dx) ** 2 + (y - y0 - t * dy) ** 2
            if d > best:
                best, at = d, i
        if best > slack * slack:
            keep.add(at)
            stack += [(a, at), (at, b)]
    return [points[i] for i in sorted(keep)]


rings = []
for feature in json.load(open(sys.argv[1], encoding="utf-8"))["features"]:
    shape = feature["geometry"]
    for polygon in shape["coordinates"] if shape["type"] == "MultiPolygon" else [shape["coordinates"]]:
        for ring in polygon:
            line = thin([tuple(p[:2]) for p in ring], 0.05)
            if len(line) > 4 and min(y for _, y in line) > -60:
                rings.append([round(v * 100) for p in line for v in p])  # hundredths of a degree
OUT.write_text(json.dumps(rings, separators=(",", ":")) + "\n", encoding="utf-8")
print(len(rings), "outlines,", OUT.stat().st_size, "bytes")
