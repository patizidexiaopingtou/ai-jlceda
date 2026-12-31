#!/usr/bin/env python3
"""贴片出线与器件下方布线检查。0 无已知硬冲突，1 冲突，2 输入不足。只读快照，不修改工程。"""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import re
import sys

DIRECTIONS = {"+x": 0, "+y": 2, "-x": 4, "-y": 6}
EPS = 1e-6


def valid_box(box):
    return (isinstance(box, (list, tuple)) and len(box) == 4
            and all(type(x) in (float, int) and math.isfinite(x) for x in box)
            and box[0] < box[2] and box[1] < box[3])


def contains(box, x, y):
    return box[0]-EPS <= x <= box[2]+EPS and box[1]-EPS <= y <= box[3]+EPS


def clip(a, b, box):
    """返回线段在闭矩形内的参数区间，两端都在外面也可命中。"""
    lo, hi = 0., 1.
    for i in (0, 1):
        d = b[i] - a[i]
        if abs(d) < EPS:
            if a[i] < box[i]-EPS or a[i] > box[i+2]+EPS:
                return None
            continue
        u, v = (box[i]-a[i])/d, (box[i+2]-a[i])/d
        lo, hi = max(lo, min(u, v)), min(hi, max(u, v))
        if lo > hi + EPS:
            return None
    return lo, hi


def touches(a, b, box, radius):
    """圆端直线扫掠与矩形相交，避免把外扩矩形四角误报为铜。"""
    x, y, u, v = box
    if (max(a[0], b[0])+radius < x or min(a[0], b[0])-radius > u
            or max(a[1], b[1])+radius < y or min(a[1], b[1])-radius > v):
        return False
    if clip(a, b, (x-radius, y, u+radius, v)) or clip(a, b, (x, y-radius, u, v+radius)):
        return True
    dx, dy = b[0]-a[0], b[1]-a[1]
    for cx, cy in ((x,y), (x,v), (u,y), (u,v)):
        t = max(0., min(1., ((cx-a[0])*dx+(cy-a[1])*dy)/(dx*dx+dy*dy or 1.)))
        if math.hypot(a[0]+t*dx-cx, a[1]+t*dy-cy) <= radius+EPS:
            return True
    return False


def zones(board):
    """已核实禁区及本体为硬约束。原始器件包络只可作避让提示。"""
    out = []
    for z in board.get("route_zones", []):
        if (not isinstance(z, dict) or set(z) != {"name", "bbox", "layers"}
                or not isinstance(z["name"], str) or not z["name"].strip() or not valid_box(z["bbox"])):
            raise ValueError("route_zones 需要 name、有效 bbox 和 layers")
        layers = z["layers"]
        if layers != "all" and (not isinstance(layers, list) or not layers or
                not all(type(n) is int and (n in (1, 2) or 15 <= n <= 44) for n in layers)):
            raise ValueError("禁区 layers 应为 all 或铜层编号数组")
        out.append((z["name"], z["bbox"], None if layers == "all" else layers, True))
    for c in board.get("components") or []:
        hard = "body_bbox" in c
        box = c.get("body_bbox", c.get("bbox"))
        if hard and not valid_box(box):
            raise ValueError("本体 body_bbox 缺失或无效")
        if valid_box(box):
            out.append((c.get("ref") or "?", box, None, hard))
    return out


def pad_rules(board):
    """返回带板坐标系允许方向的焊盘副本，保留原快照。"""
    pads = [dict(p) for p in board.get("pad_centers") or []]
    pairs = defaultdict(list)
    for p in pads:
        ref = p.get("ref") or ""
        if re.fullmatch(r"(?:R|C|L|FB|D|F)\d+", ref, re.I):
            pairs[ref].append(p)
    for p in pads:
        p["_dirs"] = ()
        if p.get("is_th") or p.get("layer") == 12:
            continue
        if "exit_dir" in p:
            if p["exit_dir"] not in DIRECTIONS:
                raise ValueError("exit_dir 应为 +x、-x、+y 或 -y")
            p["_dirs"] = (DIRECTIONS[p["exit_dir"]],)
            p["_basis"] = "declared"
            continue
        pair = pairs.get(p.get("ref"), [])
        if len(pair) == 2:
            q = pair[1] if pair[0] is p else pair[0]
            dx, dy = p["x"]-q["x"], p["y"]-q["y"]
            if p.get("layer") == q.get("layer") and not q.get("is_th") and (abs(dx)<EPS) != (abs(dy)<EPS):
                p["_dirs"] = ((0 if dx > 0 else 4) if abs(dx)>EPS else (2 if dy > 0 else 6),)
                p["_basis"] = "two_pad_axis"
                continue
        if str(p.get("shape") or "").upper() not in ("", "RECT", "RECTANGLE", "ROUNDRECT"):
            continue
        w, h = dimensions(p, 1.)
        if w and h and abs(w-h)>EPS:
            p["_dirs"] = (0, 4) if w > h else (2, 6)
            p["_basis"] = "long_axis"
    return pads


def dimensions(p, mm):
    rot = float(p.get("rotation") or 0) % 180
    if rot not in (0, 90):
        return 0, 0
    for suffix, scale in (("_mil", .0254/mm), ("_mm", 1/mm), ("", 1)):
        w = p.get("width"+suffix if suffix else "w")
        h = p.get("height"+suffix if suffix else "h")
        if w and h and w > 0 and h > 0:
            return (w*scale, h*scale) if rot == 0 else (h*scale, w*scale)
    return 0, 0


def check(board, tracks, vias):
    unit = board.get("unit", "pcb_mil")
    if unit not in ("pcb_mil", "mm"):
        raise ValueError("无法识别坐标单位")
    mm = .0254 if unit == "pcb_mil" else 1.
    regions = zones(board)
    by_net = defaultdict(list)
    pads = pad_rules(board)
    assessed = 0
    for p in pads:
        if p.get("net"):
            by_net[p["net"], p.get("layer")].append(p)
        w, h = dimensions(p, mm)
        if p["_dirs"] and w and h:
            assessed += 1
    issues, missing_width = [], 0
    for is_via, items in ((False, tracks), (True, vias)):
        for i, t in enumerate(items):
            net = t.get("net") or ""
            if is_via:
                a = b = (t["x"], t["y"])
                layer = 12
                width = (t.get("outer_dia_mil") or t.get("dia_mil") or 0)*.0254/mm
            else:
                a, b = (t["x1"], t["y1"]), (t["x2"], t["y2"])
                layer = t["layer"]
                width = (t.get("width_mil") or 0)*.0254/mm or (t.get("width_mm") or 0)/mm
            if width <= 0:
                missing_width += 1
            base = dict(net=net, layer=layer, track_id=t.get("id") or ("V" if is_via else "T")+str(i),
                        x=a[0], y=a[1], end=list(b))
            if not is_via:
                for p in by_net[net, layer]:
                    if not p["_dirs"]:
                        continue
                    w, h = dimensions(p, mm)
                    if not w or not h:
                        continue
                    x, y = p["x"], p["y"]
                    box = (x-w/2, y-h/2, x+w/2, y+h/2)
                    section = clip(a, b, box)
                    if not section:
                        continue
                    for start, stop in ((a, b), (b, a)):
                        if contains(box, *stop):
                            continue
                        dx, dy = stop[0]-start[0], stop[1]-start[1]
                        direction = None
                        if abs(dy)<EPS:
                            direction = 0 if dx>0 else 4
                        elif abs(dx)<EPS:
                            direction = 2 if dy>0 else 6
                        if direction in p["_dirs"]:
                            continue
                        expected = [k for k, v in DIRECTIONS.items() if v in p["_dirs"]]
                        issues.append(dict(base, code="PCB.ROUTE.PAD_SIDE_EXIT", severity="BLOCK",
                                           ref=p.get("ref"), pad=p.get("pad_number"), x=x, y=y,
                                           basis=p["_basis"], expected=expected,
                                           detail=f"焊盘 ({x},{y}) 按 {p['_basis']} 应从 {'/'.join(expected)} 居中直出"))
                        break
            for ref, box, layers, hard in regions:
                if not is_via and layers and layer not in layers:
                    continue
                if not touches(a, b, box, max(0., width)/2):
                    continue
                if not hard and not is_via:
                    # 原始外框常含焊盘和文字。仅跳过由同层同网实际焊盘引出的局部线段。
                    local = False
                    for p in by_net[net, layer]:
                        if p.get("ref") and p["ref"] != ref:
                            continue
                        if not contains(box, p["x"], p["y"]):
                            continue
                        w, h = dimensions(p, mm)
                        if any(abs(x-p["x"]) <= w/2+EPS and abs(y-p["y"]) <= h/2+EPS for x,y in (a,b)):
                            local = True
                            break
                    if local:
                        continue
                issues.append(dict(base, ref=ref, bbox=list(box), severity="BLOCK" if hard else "WARN",
                                   code="PCB.ROUTE.BODY_KEEPOUT" if hard else "PCB.ROUTE.BODY_REVIEW",
                                   detail=f"{ref} 禁走区与铜相交" if hard else f"复核 {ref} 外框下方的线或孔，需确认本体范围"))
    return issues, dict(confirmed_zones=sum(z[3] for z in regions), envelope_zones=sum(not z[3] for z in regions),
                        direction_pads=assessed, smd_pads=sum(not p.get("is_th") and p.get("layer")!=12 for p in pads),
                        centerline_only=missing_width)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--board", required=True)
    args = ap.parse_args()
    try:
        raw = json.loads(Path(args.board).read_text("utf-8-sig"))
        if not isinstance(raw.get("tracks"), list) or not isinstance(raw.get("pad_centers"), list):
            raise ValueError("缺少 tracks 或 pad_centers")
        if not raw["tracks"] and not raw.get("via_centers"):
            raise ValueError("需要实际直线或过孔")
        issues, scope = check(raw, raw["tracks"], raw.get("via_centers", []))
        print(json.dumps(dict(scope=scope, findings=issues, excluded=["polylines", "arcs", "pours"]), ensure_ascii=False))
        return int(any(i["severity"] == "BLOCK" for i in issues))
    except (ValueError, AttributeError, TypeError, OSError, KeyError) as exc:
        print("BLOCKED:", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())

