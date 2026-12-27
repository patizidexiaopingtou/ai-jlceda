#!/usr/bin/env python3
"""Read-only screening of two-layer LINE chains. Not a timing or pad connectivity test.
Exit 0 on measurement, 2 on invalid or unsupported input.
"""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
from pcb_track_compare import board, grid


def crosses(a, b, c, d):
    """Reject interior intersections, including overlapping collinear segments."""
    def turn(u, v, w):
        return (v[0]-u[0])*(w[1]-u[1]) - (v[1]-u[1])*(w[0]-u[0])
    for i in (0, 1):
        if max(min(a[i], b[i]), min(c[i], d[i])) > min(max(a[i], b[i]), max(c[i], d[i])):
            return False
    if a in (c, d) or b in (c, d):
        return any(turn(x, y, z) == 0 and (z[0]-x[0])*(z[0]-y[0]) +
                   (z[1]-x[1])*(z[1]-y[1]) < 0
                   for x, y, z in ((a,b,c),(a,b,d),(c,d,a),(c,d,b)))
    return turn(a,b,c)*turn(a,b,d) <= 0 and turn(c,d,a)*turn(c,d,b) <= 0


def chain(lines, vias, net):
    graph = defaultdict(set)
    segments = defaultdict(list)
    lengths = defaultdict(float)
    def edge(a, b):
        if a == b or b in graph[a]:
            raise ValueError(net + ": zero or duplicate edge")
        graph[a].add(b)
        graph[b].add(a)
    for r in lines:
        if r["netName"] != net:
            continue
        layer = r["layerId"]
        if layer not in (1, 2) or grid(r["width"]) <= 0:
            raise ValueError(net + ": unsupported layer or width")
        a, b = [(grid(r[k+"X"]), grid(r[k+"Y"]), layer) for k in ("start","end")]
        edge(a, b)
        if any(crosses(a,b,c,d) for c,d in segments[layer]):
            raise ValueError(net + ": crossing or overlap")
        segments[layer].append((a,b))
        lengths[layer] += math.dist(a[:2],b[:2]) * 0.0254 / 10000
    if not lengths:
        raise ValueError(net + ": no tracks")
    holes = []
    for (name,x,y,_,_), count in vias.items():
        if name != net:
            continue
        if count != 1 or any((x,y,l) not in graph for l in (1,2)):
            raise ValueError(net + ": unmatched or repeated via")
        edge((x,y,1),(x,y,2))
        holes.append([x/10000,y/10000])
    ends = sorted(k for k,v in graph.items() if len(v)==1)
    if len(ends)!=2 or any(len(v)>2 for v in graph.values()):
        raise ValueError(net + ": branch, loop or disconnected path")
    seen = set()
    todo = ends[:1]
    while todo:
        p = todo.pop()
        seen.add(p)
        todo.extend(graph[p]-seen)
    if len(seen)!=len(graph):
        raise ValueError(net + ": disconnected island")
    return dict(net=net, length_mm=sum(lengths.values()), layer_mm=dict(lengths),
                vias_mil=sorted(holes), ends_xy_mil_layer=[[x/10000,y/10000,l] for x,y,l in ends])


def measure(text, p, n):
    if not p.strip() or not n.strip() or p == n:
        raise ValueError("two different named nets required")
    uid, lines, vias = board(text)
    for raw in text.splitlines():
        if not raw.strip():
            continue
        h, b = raw.split("||",1)
        if json.loads(h)["type"] not in ("LINE","VIA"):
            obj = json.loads(b.rstrip("|"))
            if isinstance(obj,dict) and obj.get("netName") in (p,n):
                raise ValueError("unsupported net geometry: "+json.loads(h)["type"])
    a,b = (chain(lines,vias,k) for k in (p,n))
    return dict(uuid=uid, p=a, n=b, signed_p_minus_n_mm=a["length_mm"]-b["length_mm"],
                same_via_count=len(a["vias_mil"])==len(b["vias_mil"]),
                scope="LINE centerlines only; confirm pad endpoints and stack separately")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source",type=Path)
    ap.add_argument("positive")
    ap.add_argument("negative")
    args = ap.parse_args()
    try:
        print(json.dumps(measure(args.source.read_text(encoding="utf-8-sig"),
                                 args.positive,args.negative),indent=2))
    except (ValueError,KeyError,TypeError,OSError) as exc:
        ap.error(str(exc))
