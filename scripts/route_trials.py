#!/usr/bin/env python3
"""两层板同级普通双端网离线试排。0 有待复核方案，1 全部淘汰，2 输入不足。无写板接口。"""
import argparse
import json
import math
import sys
from pathlib import Path

import pcb_router as router
import pcb_routing_guard as guard


def unique(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError("重复键 " + k)
        obj[k] = v
    return obj


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def options(board, job):
    keys = {"nets", "width_mil", "clearance_mil", "grid_mil", "via_dia_mil", "via_drill_mil"}
    if set(job) != keys or not all(router.positive(job[k]) for k in keys - {"nets"}):
        raise ValueError("核对任务字段及正数尺寸 " + str(sorted(keys)))
    names = job["nets"]
    if (not isinstance(names, list) or not 1 <= len(names) <= 8
            or not all(isinstance(n, str) and n and n == n.strip() for n in names)
            or len(names) != len(set(names))):
        raise ValueError("仅接受 1–8 个不重复的同级普通网名")
    if board.get("unit") != "pcb_mil" or not (board.get("board_bbox") or board.get("board_circle")):
        raise ValueError("缺少 pcb_mil 单位或真实板框")
    for key in ("pad_centers", "tracks", "via_centers", "holes", "prohibit_regions"):
        if not isinstance(board.get(key), list):
            raise ValueError("需要 snapshot-board 的 " + key)
    for key in ("tracks", "via_centers", "polylines", "arc_endpoints", "fill_centers", "pours"):
        if any(t.get("net") in names for t in board.get(key, [])):
            raise ValueError("目标网已有图元，先核查原通路，不能叠画：" + key)
    pads = {n: [] for n in names}
    for p in board["pad_centers"]:
        if p.get("net") in pads:
            pads[p["net"]].append(p)
        if (not router.positive(p.get("width_mil")) or not router.positive(p.get("height_mil"))
                or p.get("layer") not in (1, 2, 12)):
            raise ValueError("焊盘尺寸或层不明确，核实快照后再试排")
    for net, pair in pads.items():
        if len(pair) != 2 or any(p.get("is_th") or p["layer"] == 12 for p in pair):
            raise ValueError(net + " 需恰好两个贴片焊盘，其他拓扑单独规划")
    layers = {p["layer"] for pair in pads.values() for p in pair}
    trials = [(1, 2)]
    if len(layers) == 1:
        trials.append(tuple(layers))
    orders = [names] if len(names) == 1 else [names, names[::-1]]
    return pads, [(order, ls) for ls in trials for order in orders]


def path_metrics(net, pair, plan):
    """按求解器输出顺序追踪首尾，换层必须有对应孔。仅统计平面铜中心线。"""
    tracks = [t for t in plan["tracks"] if t["net"] == net]
    vias = [v for v in plan["vias"] if v["net"] == net]
    def point(p):
        return round(p["x"], 3), round(p["y"], 3), p["layer"]
    cur = point(pair[0])
    used = 0
    lengths = {1: 0.0, 2: 0.0}
    for t in tracks:
        start = (t["x1"], t["y1"], t["layer"])
        if cur != start and used < len(vias):
            v = vias[used]
            if cur == (v["x"], v["y"], v["from_layer"]):
                cur = v["x"], v["y"], v["to_layer"]
                used += 1
        if cur != start:
            return None
        cur = t["x2"], t["y2"], t["layer"]
        lengths[t["layer"]] += math.hypot(cur[0] - start[0], cur[1] - start[1]) * 0.0254
    if not tracks or cur != point(pair[1]) or used != len(vias):
        return None
    return {"vias": used, "segments": len(tracks), "length_mm": round(sum(lengths.values()), 4),
            "bottom_mm": round(lengths[2], 4)}


def geometry_key(plan):
    lines = sorted((t["net"], t["layer"], t["width_mil"],
                    tuple(sorted(((t["x1"], t["y1"]), (t["x2"], t["y2"])))))
                   for t in plan["tracks"])
    vias = sorted((v["net"], v["x"], v["y"], v["dia_mil"], v["drill_mil"]) for v in plan["vias"])
    return tuple(lines), tuple(vias)


def batch_gap(tracks):
    """只量本批同层异网直线铜边。无可比对象时返回 null。"""
    gaps = (router.line_distance(a, b) - (a["width_mil"] + b["width_mil"]) / 2
            for i, a in enumerate(tracks) for b in tracks[:i]
            if a["layer"] == b["layer"] and a["net"] != b["net"])
    gap = min(gaps, default=None)
    return round(gap, 4) if gap is not None else None


def compare(board, job):
    pads, variants = options(board, job)
    args = {k: v for k, v in job.items() if k != "nets"}
    args["default_width_mil"] = args.pop("width_mil")
    results = []
    for i, (order, layers) in enumerate(variants):
        plan = router.route_pcb_nets(board, order, layers=layers, **args)
        row = dict(id=chr(65+i), order=order, layers=list(layers), state="BLOCK", plan=plan)
        results.append(row)
        if plan["status"] != "PASS":
            row["reason"] = [p for p in plan["per_net"] if p["status"] != "ROUTED"]
            continue
        row["metrics"] = {n: path_metrics(n, pads[n], plan) for n in order}
        broken = [n for n, m in row["metrics"].items() if m is None]
        if broken:
            row["reason"] = {"endpoint_or_layer_break": broken}
            continue
        vias = [dict(v, outer_dia_mil=v["dia_mil"], hole_dia_mil=v["drill_mil"]) for v in plan["vias"]]
        geometry = dict(board, tracks=plan["tracks"], polylines=[], via_centers=board["via_centers"] + vias)
        audit = guard.check_routing_angles(geometry, guard.load_routing_rules(), candidate_vias=vias)
        row["escape_scope"] = audit["escape_scope"]
        row["warnings"] = audit["warnings"]
        row["reason"] = audit["violations"]
        if not row["reason"] and audit["overall"] in ("PASS", "PASS_WITH_WARN"):
            row["state"] = "REVIEW"
    valid = [r for r in results if r["state"] == "REVIEW"]
    seen = {}
    for row in valid:
        key = geometry_key(row["plan"])
        row["same_geometry_as"] = seen.get(key)
        seen.setdefault(key, row["id"])
        row["batch_track_gap_mil"] = batch_gap(row["plan"]["tracks"])
        row["delta_vs_base"] = {
            n: {k: round(v - valid[0]["metrics"][n][k], 4) for k, v in metrics.items()}
            for n, metrics in row["metrics"].items()
        }
        row["worse_than_first_valid"] = {
            n: [k for k, v in metrics.items() if v > valid[0]["metrics"][n][k]]
            for n, metrics in row["metrics"].items()
        }
    return {"unique_candidates": len(seen), "status": "REVIEW" if valid else "BLOCK", "base_trial": valid[0]["id"] if valid else None,
            "not_checked": ["actual_return_copper", "timing", "native_DRC", "all_pad_and_outline_clearances"],
            "job": job, "trials": results}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("board", "job", "json-out"):
        parser.add_argument("--" + key, required=True)
    args = parser.parse_args(argv)
    try:
        result = compare(read(args.board), read(args.job))
        with Path(args.json_out).open("x", encoding="utf-8") as out:
            json.dump(result, out, ensure_ascii=False, indent=2, allow_nan=False)
        print("候选", result["status"], "base_trial", result["base_trial"], "不同几何数", result["unique_candidates"])
        for row in result["trials"]:
            print(row["id"], row["state"], row["order"], row["layers"],
                  "same_geometry_as", row.get("same_geometry_as"), "batch_track_gap_mil", row.get("batch_track_gap_mil"),
                  "告警", sorted({v.get("code", "?") for v in row.get("warnings", [])}))
            if row["state"] != "REVIEW":
                print("阻断", str(row["reason"])[:250])
            elif not row["same_geometry_as"]:
                print("metrics", row["metrics"])
                if row["id"] != result["base_trial"]:
                    print("delta_vs_base", row["delta_vs_base"])
        print("not_checked", result["not_checked"], "离线候选不可直接写板。")
        return 0 if result["status"] == "REVIEW" else 1
    except (ValueError, TypeError, KeyError, OSError, IndexError, AttributeError, ArithmeticError) as exc:
        print("BLOCKED:", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    router._utf8()
    sys.exit(main())

