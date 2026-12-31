#!/usr/bin/env python3
"""两层板重铺后直线中心线对层参考铜复核。0 待复核，1 缺口超限，2 证据不足。"""
import argparse
import math
import sys

import layout_trials as lt

check = lt.require


def ring_data(points):
    check(isinstance(points, list) and len(points) >= 4 and points[0] == points[-1]
          and all(isinstance(p, list) and len(p) == 2 and lt.finite(*p) for p in points), '需闭合有限坐标环')
    edges = list(zip(points, points[1:]))
    check(abs(math.fsum(a[0]*b[1]-a[1]*b[0] for a,b in edges)) > 1e-10, '退化铜区')
    x, y = zip(*points)
    return (min(x), min(y), max(x), max(y)), edges


def prepare(ground, revision):
    check(isinstance(revision, str) and revision.strip() and revision == ground['revision']
          and ground['unit'] == 'pcb_mil', '需同版同坐标系和 pcb_mil')
    check(ground['connectivity_verified'] is True and ground['source'] in ('gerber', 'rebuilt', 'synthetic')
          and isinstance(ground['reference'], str) and ground['reference'].strip(), '缺少已核实连通的参考铜或来源')
    check(set(ground['layers']) == {'1','2'}, '需明确两层实际铜，空层用空数组')
    layers = {}
    for key, polys in ground['layers'].items():
        check(isinstance(polys, list) and all(isinstance(poly, list) and poly for poly in polys), '需要多边形数组')
        layers[int(key)] = [[ring_data(ring) for ring in poly] for poly in polys]
    return layers


def cover(a, b, polys):
    """沿直线参数 t 计算铜区并集。环穿越用半开规则，共线边界保守记缺口。"""
    x, y = a
    dx, dy = b[0]-x, b[1]-y
    d2 = dx*dx+dy*dy
    check(d2 > 0 and math.isfinite(d2), '线段长度无效')
    x0, y0, x1, y1 = min(x,b[0]), min(y,b[1]), max(x,b[0]), max(y,b[1])
    covered, boundary = [], []
    for poly in polys:
        hits = []
        for (u,v,w,z), edges in poly:
            if w < x0 or z < y0 or u > x1 or v > y1:
                continue
            for (p,q),(r,s) in edges:
                h = dx*(q-y)-dy*(p-x)
                k = dx*(s-y)-dy*(r-x)
                if h == k == 0:
                    boundary.append(sorted((((p-x)*dx+(q-y)*dy)/d2, ((r-x)*dx+(s-y)*dy)/d2)))
                elif (h > 0) != (k > 0):
                    t = ((p-x)*dx+(q-y)*dy + h/(h-k)*((r-p)*dx+(s-q)*dy))/d2
                    hits.append(t)
        hits.sort()
        check(len(hits) % 2 == 0, '铜区边界异常')
        covered.extend(zip(hits[::2], hits[1::2]))
    changes = {0.: [0,0], 1.: [0,0]}
    for kind, intervals in enumerate((covered, boundary)):
        for lo, hi in intervals:
            lo, hi = max(0., lo), min(1., hi)
            if hi > lo:
                changes.setdefault(lo, [0,0])[kind] += 1
                changes.setdefault(hi, [0,0])[kind] -= 1
    gaps = []
    n = edge = 0
    prev = 0.
    for t, (dc, de) in sorted(changes.items()):
        if t > prev and (not n or edge):
            if gaps and gaps[-1][1] == prev:
                gaps[-1][1] = t
            else:
                gaps.append([prev,t])
        prev, n, edge = t, n+dc, edge+de
    return math.sqrt(d2), gaps


def audit(traces, ground, names, limit=None):
    check(traces['unit'] == 'pcb_mil' and isinstance(traces['tracks'], list), '需 pcb_mil 的直线回读')
    check(names and all(isinstance(n,str) and n.strip() and n != ground['reference'] for n in names)
          and len(set(names)) == len(names), '逐网指定非参考网')
    check(limit is None or (lt.finite(limit) and limit >= 0), '缺口上限应非负')
    layers = prepare(ground, traces['revision'])
    stats = {n: dict(length_mm=0., gap_mm=0., longest_segment_gap_mm=0., gaps=[]) for n in names}
    for i, line in enumerate(traces['tracks']):
        if line['net'] not in stats:
            continue
        layer = line['layer']
        a, b = lt.ends(line)
        check(type(layer) is int and layer in (1,2) and lt.finite(*a,*b), '线段层或坐标不明')
        length, gaps = cover(a, b, layers[3-layer])
        row = stats[line['net']]
        row['length_mm'] += length*.0254
        for lo,hi in gaps:
            size = (hi-lo)*length*.0254
            row['gap_mm'] += size
            row['longest_segment_gap_mm'] = max(row['longest_segment_gap_mm'], size)
            row['gaps'].append(dict(index=i, layer=layer, length_mm=round(size,8),
                                    xy_mil=[[round(x+t*(z-x),6) for x,z in zip(a,b)] for t in (lo,hi)]))
    failures = []
    for name, row in stats.items():
        check(row['length_mm'] > 0, '缺少目标线 ' + name)
        if limit is not None and row['gap_mm'] > limit+1e-9:
            failures.append(name)
        row['coverage_pct'] = round(100*(1-row['gap_mm']/row['length_mm']),6)
        for key in ('length_mm','gap_mm','longest_segment_gap_mm'):
            row[key] = round(row[key],8)
    return dict(status='BLOCK' if failures else 'REVIEW', over_budget=failures, total_gap_limit_mm=limit,
                revision=traces['revision'], source=ground['source'], reference=ground['reference'], nets=stats,
                not_checked=['reference_connectivity_by_this_tool','trace_width_coverage','return_current','arcs','vias','EMC'])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for k in ('traces','ground','json-out'):
        ap.add_argument('--'+k, required=True)
    ap.add_argument('--net', action='append', required=True)
    ap.add_argument('--max-total-gap-mm', type=float)
    args = ap.parse_args()
    try:
        result = audit(lt.trials.read(args.traces), lt.trials.read(args.ground), args.net, args.max_total_gap_mm)
        lt.save(args.json_out, result)
        print(result['status'], result['source'], 'over_budget', result['over_budget'])
        for n,v in result['nets'].items():
            print(n, 'coverage_pct', v['coverage_pct'], 'gap_mm', v['gap_mm'])
        return int(result['status']=='BLOCK')
    except (ValueError, TypeError, KeyError, OSError, IndexError, AttributeError, ArithmeticError) as exc:
        print('BLOCKED', exc, file=sys.stderr)
        return 2


if __name__ == '__main__':
    lt._utf8()
    sys.exit(main())

