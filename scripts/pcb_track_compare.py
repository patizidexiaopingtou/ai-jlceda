#!/usr/bin/env python3
"""Offline comparison of expected vs read-back single-board .epcb2 tracks and vias."""
import argparse
import json
import math
import sys
from pathlib import Path
from collections import Counter, defaultdict
from decimal import Decimal


def grid(x):
    if isinstance(x, bool) or not isinstance(x, (int, float, Decimal)):
        raise ValueError("numeric geometry required")
    v = Decimal(str(x))
    if not v.is_finite():
        raise ValueError("nonfinite geometry")
    return int(round(v * 10000))


def profiles(lines):
    """Sweep signed endpoints along canonical integer lines. Preserve multiplicities."""
    groups = defaultdict(Counter)
    for r in lines:
        x, y, a, b, w = (grid(r[k]) for k in ("startX", "startY", "endX", "endY", "width"))
        dx, dy = a-x, b-y
        if w <= 0 or (dx == 0 and dy == 0):
            raise ValueError("invalid track geometry")
        if dx < 0 or (dx == 0 and dy < 0):
            x, y, a, b = a, b, x, y
            dx, dy = -dx, -dy
        g = math.gcd(dx, dy)
        u, v = dx//g, dy//g
        key = (r["netName"], r["layerId"], w, u, v, u*y-v*x)
        groups[key][x, y] += 1
        groups[key][a, b] -= 1
    if not groups:
        raise ValueError("no LINE records")
    return groups


def geometry_delta(expected, actual):
    left, right = profiles(expected), profiles(actual)
    delta = []
    for key in sorted(set(left) | set(right)):
        events = left[key].copy()
        events.subtract(right[key])
        count = 0
        prev = None
        for p, change in sorted(events.items()):
            if not change:
                continue
            if count:
                delta.append(dict(net=key[0], layer=key[1], width=key[2]/10000,
                                  change="missing" if count > 0 else "extra",
                                  copies=abs(count), xy=[i/10000 for i in prev+p]))
            prev, count = p, count+change
    return delta


def board(text):
    uid = None
    seen = set()
    lines = []
    vias = Counter()
    for raw in text.splitlines():
        if not raw.strip():
            continue
        h, b = raw.split("||", 1)
        h = json.loads(h)
        b = json.loads(b[:-1] if b.endswith("|") else b, parse_float=Decimal)
        t = h["type"]
        if t == "DOCHEAD":
            if uid or b["docType"] != "PCB" or not b["uuid"]:
                raise ValueError("one PCB required")
            uid = b["uuid"]
        elif not uid:
            raise ValueError("missing PCB header")
        elif t in ("VIA", "LINE"):
            if not h.get("id") or h["id"] in seen or not isinstance(b, dict):
                raise ValueError("need unique active primitives, not history")
            seen.add(h["id"])
            if not isinstance(b["netName"], str):
                raise ValueError("invalid net")
            if t == "LINE":
                if type(b["layerId"]) is not int:
                    raise ValueError("invalid layer")
                lines.append(b)
            else:
                x, y, hole, diameter = [grid(b[k]) for k in
                                        ("centerX", "centerY", "holeDiameter", "viaDiameter")]
                if not 0 < hole < diameter or b.get("viaType") != "NORMAL":
                    raise ValueError("only normal through vias supported")
                vias[b["netName"], x, y, hole, diameter] += 1
    if not uid or not lines:
        raise ValueError("missing document or tracks")
    return uid, lines, vias


def compare(expected, actual):
    u, l, v = board(expected)
    w, r, z = board(actual)
    if u != w:
        raise ValueError("PCB UUID mismatch")
    tracks = geometry_delta(l, r)
    vias = [dict(change=label, net=k[0], xy_hole_diameter=[i/10000 for i in k[1:]], copies=n)
            for label, diff in (("missing", v-z), ("extra", z-v)) for k, n in sorted(diff.items())]
    return dict(uuid=u, match=not tracks and not vias, line_delta=tracks, via_delta=vias,
                scope="LINE and NORMAL VIA only, 0.0001 mil grid")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("expected", type=Path)
    ap.add_argument("actual", type=Path)
    args = ap.parse_args()
    try:
        result = compare(args.expected.read_text(encoding="utf-8-sig"),
                         args.actual.read_text(encoding="utf-8-sig"))
    except (KeyError, ValueError, OSError, ArithmeticError, TypeError) as exc:
        print("BLOCKED", exc, file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["match"] else 1


if __name__ == "__main__":
    sys.exit(main())
