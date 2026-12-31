#!/usr/bin/env python3
"""PCB 确定性约束布局求解器（纯标准库，离线求解 + 可选内置 CLI 写回）。

直接复用 pcb_routing_guard.py snapshot-board 导出的 board.json 与声明式布局意图 JSON
（兼容 assets/placement-rules.template.json 的 near/apart 规则），在锁定机械孔、板框边界与
用户固定件的前提下，采用多候选（Best-of-N）分区排布 + 全包络 BBox 碰撞分离 + 约束微调求解，
输出零重叠、满足距离约束并优化鼠线长度（HPWL）的确定性坐标方案。

用法示例：
  python scripts/pcb_placer.py solve --board board.json --intent placement-intent.json --json-out plan.json
  python scripts/pcb_placer.py solve --board board.json --rules placement-rules.json --candidates 5 --apply

退出码：0 求解成功且零硬违例；1 存在未消除的重叠/越界/距离硬违例（BLOCK）；2 输入非法或 CLI 异常（BLOCKED）。
"""
import argparse
import json
import math
import random
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RULES_PATH = ROOT / "data" / "design-rules.json"
sys.path.insert(0, str(HERE))
import cli_client as bc  # noqa: E402

DOC_TYPE_PCB = 3
MIL_PER_MM = 1000 / 25.4


def _utf8():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass


def load_rules():
    if RULES_PATH.exists():
        return json.loads(RULES_PATH.read_text(encoding="utf-8"))
    return {}


def _load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _write_json(path, obj, overwrite=False):
    p = Path(path)
    if p.exists() and not overwrite:
        raise ValueError(f"输出文件已存在，拒绝覆盖：{p}（如需覆盖请传 --overwrite）")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _snap(val, grid_mil):
    if grid_mil <= 0:
        return round(float(val), 3)
    return round(round(float(val) / grid_mil) * grid_mil, 3)


def _bbox_edge_dist_mil(a, b):
    dx = max(0.0, max(a[0] - b[2], b[0] - a[2]))
    dy = max(0.0, max(a[1] - b[3], b[1] - a[3]))
    return math.hypot(dx, dy)


def _rect_overlap_depth(a, b, gap=0.0):
    ox = min(a[2], b[2]) - max(a[0], b[0]) + gap
    oy = min(a[3], b[3]) - max(a[1], b[1]) + gap
    if ox > 0.0 and oy > 0.0:
        return ox, oy
    return 0.0, 0.0


def _build_comp_models(board, intent):
    """把 board.json 的器件转换成可求解模型（保留相对中心与真实包络尺寸）。"""
    fixed_set = {str(r).strip().upper() for r in (intent.get("fixed") or [])}
    edge_map = {}
    for item in intent.get("edges") or []:
        ref = str(item.get("ref") or "").strip().upper()
        side = str(item.get("side") or "").strip().lower()
        if ref and side in ("left", "right", "top", "bottom"):
            edge_map[ref] = side

    zone_map = {}
    for z in intent.get("zones") or []:
        zname = str(z.get("name") or "")
        zbox = z.get("rect_norm") or [0.0, 0.0, 1.0, 1.0]  # 归一化板框区域 [x0,y0,x1,y1] in [0,1]
        for ref in z.get("refs") or []:
            zone_map[str(ref).strip().upper()] = (zname, [float(v) for v in zbox])

    models = {}
    for c in board.get("components") or []:
        ref = str(c.get("ref") or "").strip().upper()
        if not ref:
            continue
        x = float(c.get("x", 0.0))
        y = float(c.get("y", 0.0))
        layer = int(c.get("layer") or 1)
        b = c.get("bbox") or c.get("pad_bbox")
        if isinstance(b, (list, tuple)) and len(b) == 4:
            x0, y0, x1, y1 = [float(v) for v in b]
            w = max(x1 - x0, 20)
            h = max(y1 - y0, 20)
            cx = (x0 + x1) / 2
            cy = (y0 + y1) / 2
            ox = x - cx
            oy = y - cy
        else:
            w, h, cx, cy, ox, oy = 80, 60, x, y, 0.0, 0.0
        models[ref] = {
            "ref": ref,
            "id": c.get("id"),
            "layer": layer,
            "orig_x": x,
            "orig_y": y,
            "cx": cx,
            "cy": cy,
            "ox": ox,
            "oy": oy,
            "w": w,
            "h": h,
            "fixed": ref in fixed_set or bool(c.get("locked")),
            "edge": edge_map.get(ref),
            "zone": zone_map.get(ref),
        }
    return models


def _extract_mech_holes(board, min_drill_mm=1.5):
    """提取需要避让的无网机械孔/安装孔。"""
    holes = []
    min_mil = min_drill_mm * MIL_PER_MM
    for h in board.get("holes") or []:
        x, y = h.get("x"), h.get("y")
        d = h.get("hole_dia_mil") or 0.0
        if x is None or y is None:
            continue
        is_mech = bool(h.get("locked")) or (not str(h.get("net") or "").strip() and float(d) >= min_mil) or h.get("kind") == "hole"
        if is_mech:
            outer = float(h.get("outer_dia_mil") or d or 60)
            r = max(outer / 2, float(d) / 2) + 12  # 预留安装螺帽/净空裕量
            holes.append((float(x), float(y), r))
    return holes


def _infer_net_graph(board, intent):
    """从 intent.nets 或 board.pad_centers 推断器件间连接网络，用于估算半周长鼠线（HPWL）。"""
    nets = defaultdict(set)
    for nname, refs in (intent.get("nets") or {}).items():
        for r in refs or []:
            nets[str(nname)].add(str(r).strip().upper())
    if not nets:
        # 从 board 的焊盘中心匹配归属器件
        comps = board.get("components") or []
        comp_boxes = []
        for c in comps:
            b = c.get("bbox") or c.get("pad_bbox")
            ref = str(c.get("ref") or "").strip().upper()
            if ref and isinstance(b, (list, tuple)) and len(b) == 4:
                comp_boxes.append((ref, [float(v) for v in b]))
        for p in board.get("pad_centers") or []:
            net = str(p.get("net") or "").strip()
            if not net or net.upper() in ("GND", "AGND", "PGND", "DGND"):
                continue  # 地网通常走平面，不主导拉扯布局
            px, py = p.get("x"), p.get("y")
            if px is None or py is None:
                continue
            for ref, b in comp_boxes:
                if b[0] - 2 <= px <= b[2] + 2 and b[1] - 2 <= py <= b[3] + 2:
                    nets[net].add(ref)
                    break
    return {k: sorted(v) for k, v in nets.items() if len(v) >= 2}


def _clamp_to_board(cx, cy, w, h, board_bbox, board_circle, edge_margin_mil, edge_side=None):
    if board_circle:
        bcx, bcy, br = float(board_circle["cx"]), float(board_circle["cy"]), float(board_circle["r"])
        max_r = max(br - edge_margin_mil - math.hypot(w, h) / 2, 1.0)
        dx, dy = cx - bcx, cy - bcy
        dist = math.hypot(dx, dy)
        if dist > max_r and dist > 1e-6:
            cx = bcx + dx * (max_r / dist)
            cy = bcy + dy * (max_r / dist)
        return cx, cy

    bx0, by0, bx1, by1 = board_bbox
    lo_x = bx0 + edge_margin_mil + w / 2
    hi_x = bx1 - edge_margin_mil - w / 2
    lo_y = by0 + edge_margin_mil + h / 2
    hi_y = by1 - edge_margin_mil - h / 2
    if lo_x > hi_x:
        lo_x = hi_x = (bx0 + bx1) / 2
    if lo_y > hi_y:
        lo_y = hi_y = (by0 + by1) / 2
    cx = min(max(cx, lo_x), hi_x)
    cy = min(max(cy, lo_y), hi_y)
    if edge_side == "left":
        cx = lo_x
    elif edge_side == "right":
        cx = hi_x
    elif edge_side == "bottom":
        cy = lo_y
    elif edge_side == "top":
        cy = hi_y
    return cx, cy


def _comp_rect(m, pos):
    cx, cy = pos[m["ref"]]
    return [cx - m["w"] / 2, cy - m["h"] / 2, cx + m["w"] / 2, cy + m["h"] / 2]


def _separate_overlaps(models, pos, mech_holes, board_bbox, board_circle, gap_mil, edge_margin_mil, grid_mil):
    """确定性迭代分离同层器件碰撞及机械孔净空冲突。"""
    refs = sorted(models.keys())
    for _ in range(90):
        moved = False
        # 1) 器件间分离（同层）
        for i in range(len(refs)):
            ra_ref = refs[i]
            ma = models[ra_ref]
            for j in range(i + 1, len(refs)):
                rb_ref = refs[j]
                mb = models[rb_ref]
                if ma["layer"] != mb["layer"]:
                    continue
                if ma["fixed"] and mb["fixed"]:
                    continue
                ra = _comp_rect(ma, pos)
                rb = _comp_rect(mb, pos)
                ox, oy = _rect_overlap_depth(ra, rb, gap=gap_mil)
                if ox <= 0.0 and oy <= 0.0:
                    continue
                push_x = ox <= oy
                ax, ay = pos[ra_ref]
                bx, by = pos[rb_ref]
                if push_x:
                    sign = 1.0 if bx >= ax else -1.0
                    delta = ox + 1.0
                    if ma["fixed"]:
                        bx += sign * delta
                    elif mb["fixed"]:
                        ax -= sign * delta
                    else:
                        ax -= sign * delta / 2
                        bx += sign * delta / 2
                else:
                    sign = 1.0 if by >= ay else -1.0
                    delta = oy + 1.0
                    if ma["fixed"]:
                        by += sign * delta
                    elif mb["fixed"]:
                        ay -= sign * delta
                    else:
                        ay -= sign * delta / 2
                        by += sign * delta / 2
                if not ma["fixed"]:
                    ax, ay = _clamp_to_board(ax, ay, ma["w"], ma["h"], board_bbox, board_circle, edge_margin_mil, ma["edge"])
                    pos[ra_ref] = (_snap(ax, grid_mil), _snap(ay, grid_mil))
                if not mb["fixed"]:
                    bx, by = _clamp_to_board(bx, by, mb["w"], mb["h"], board_bbox, board_circle, edge_margin_mil, mb["edge"])
                    pos[rb_ref] = (_snap(bx, grid_mil), _snap(by, grid_mil))
                moved = True

        # 2) 机械孔净空分离
        for ref in refs:
            m = models[ref]
            if m["fixed"]:
                continue
            r = _comp_rect(m, pos)
            cx, cy = pos[ref]
            for hx, hy, hr in mech_holes:
                hr_rect = [hx - hr, hy - hr, hx + hr, hy + hr]
                ox, oy = _rect_overlap_depth(r, hr_rect, gap=gap_mil)
                if ox > 0.0 and oy > 0.0:
                    if ox <= oy:
                        cx += (ox + 2) * (1.0 if cx >= hx else -1.0)
                    else:
                        cy += (oy + 2) * (1.0 if cy >= hy else -1.0)
                    cx, cy = _clamp_to_board(cx, cy, m["w"], m["h"], board_bbox, board_circle, edge_margin_mil, m["edge"])
                    pos[ref] = (_snap(cx, grid_mil), _snap(cy, grid_mil))
                    r = _comp_rect(m, pos)
                    moved = True
        if not moved:
            break


def _evaluate_layout(models, pos, dist_rules, nets, mech_holes, board_bbox, board_circle, gap_mil, edge_margin_mil, overlap_tol_mil):
    """计算布局多维指标与综合惩罚分（越低越好）。"""
    refs = sorted(models.keys())
    overlaps = []
    hole_hits = []
    out_of_board = []
    for i in range(len(refs)):
        ma = models[refs[i]]
        ra = _comp_rect(ma, pos)
        # 板框检查
        if board_circle:
            bcx, bcy, br = float(board_circle["cx"]), float(board_circle["cy"]), float(board_circle["r"])
            corners = [(ra[0], ra[1]), (ra[0], ra[3]), (ra[2], ra[1]), (ra[2], ra[3])]
            if any(math.hypot(x - bcx, y - bcy) > br - edge_margin_mil + 2 for x, y in corners):
                out_of_board.append(ma["ref"])
        else:
            bx0, by0, bx1, by1 = board_bbox
            if ra[0] < bx0 + edge_margin_mil - 2 or ra[2] > bx1 - edge_margin_mil + 2 or ra[1] < by0 + edge_margin_mil - 2 or ra[3] > by1 - edge_margin_mil + 2:
                out_of_board.append(ma["ref"])
        # 机械孔碰撞检查
        for hx, hy, hr in mech_holes:
            ox, oy = _rect_overlap_depth(ra, [hx - hr, hy - hr, hx + hr, hy + hr], gap=0.0)
            if ox > 1.0 and oy > 1.0:
                hole_hits.append(ma["ref"])
                break
        # 同层重叠检查
        for j in range(i + 1, len(refs)):
            mb = models[refs[j]]
            if ma["layer"] != mb["layer"]:
                continue
            rb = _comp_rect(mb, pos)
            ox, oy = _rect_overlap_depth(ra, rb, gap=0.0)
            if ox > overlap_tol_mil and oy > overlap_tol_mil:
                overlaps.append([ma["ref"], mb["ref"]])

    # 距离规则 near / apart 检查
    rule_violations = []
    rule_penalty = 0.0
    for r in dist_rules:
        ra_ref = str(r.get("ref_a") or "").strip().upper()
        rb_ref = str(r.get("ref_b") or "").strip().upper()
        if ra_ref not in models or rb_ref not in models:
            continue
        metric = str(r.get("metric") or "bbox_edge").lower()
        if metric == "center":
            dist_mil = math.hypot(pos[ra_ref][0] - pos[rb_ref][0], pos[ra_ref][1] - pos[rb_ref][1])
        else:
            dist_mil = _bbox_edge_dist_mil(_comp_rect(models[ra_ref], pos), _comp_rect(models[rb_ref], pos))
        dist_mm = dist_mil / MIL_PER_MM
        rtype = str(r.get("type") or "").lower()
        if rtype == "near":
            max_mm = float(r.get("max_mm", 5))
            if dist_mm > max_mm + 1e-3:
                excess = dist_mm - max_mm
                rule_penalty += excess * 200
                rule_violations.append({"id": r.get("id"), "type": "near", "ref_a": ra_ref, "ref_b": rb_ref, "actual_mm": round(dist_mm, 3), "limit_mm": max_mm})
        elif rtype == "apart":
            min_mm = float(r.get("min_mm", 10))
            if dist_mm < min_mm - 1e-3:
                shortfall = min_mm - dist_mm
                rule_penalty += shortfall * 200
                rule_violations.append({"id": r.get("id"), "type": "apart", "ref_a": ra_ref, "ref_b": rb_ref, "actual_mm": round(dist_mm, 3), "limit_mm": min_mm})

    # 半周长鼠线估算（HPWL，mm）
    hpwl_mil = 0.0
    for nname, nrefs in nets.items():
        pts = [pos[r] for r in nrefs if r in pos]
        if len(pts) >= 2:
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            hpwl_mil += (max(xs) - min(xs)) + (max(ys) - min(ys))
    hpwl_mm = hpwl_mil / MIL_PER_MM

    hard_cnt = len(overlaps) + len(hole_hits) + len(out_of_board) + len(rule_violations)
    score = (
        len(overlaps) * 50000
        + len(hole_hits) * 40000
        + len(out_of_board) * 30000
        + rule_penalty
        + hpwl_mm
    )
    return {
        "score": round(score, 2),
        "hard_violations": hard_cnt,
        "overlap_count": len(overlaps),
        "overlaps": overlaps,
        "hole_collisions": sorted(set(hole_hits)),
        "out_of_board": sorted(set(out_of_board)),
        "rule_violations": rule_violations,
        "hpwl_mm": round(hpwl_mm, 2),
    }


def solve_pcb_placement(board, intent=None, dist_rules=None, candidates=5, seed=42, rules=None):
    """Best-of-N 确定性约束布局求解主入口。"""
    rules = rules or load_rules()
    intent = intent or {}
    pl_cfg = (rules.get("pcb") or {}).get("placement") or {}
    pcfg = ((rules.get("solver") or {}).get("pcb_placer")) or {}
    gap_mm = float(intent.get("min_clearance_mm", max(float(pl_cfg.get("min_component_clearance_warn_mm", 0)), float(pcfg.get("min_clearance_mm", 0)))))
    edge_mm = float(intent.get("board_edge_margin_mm", max(float(pl_cfg.get("board_edge_warn_mm", 0)), float(pcfg.get("board_edge_margin_mm", 1.0)))))
    grid_mm = float(intent.get("grid_mm", pcfg.get("grid_mm", 1 / 4)))
    overlap_tol_mil = float(pcfg.get("overlap_tol_mil", 1 / 2))
    gap_mil = gap_mm * MIL_PER_MM
    edge_mil = edge_mm * MIL_PER_MM
    grid_mil = grid_mm * MIL_PER_MM

    board_circle = board.get("board_circle")
    board_bbox = board.get("board_bbox")
    if not board_bbox and board_circle:
        cx, cy, r = float(board_circle["cx"]), float(board_circle["cy"]), float(board_circle["r"])
        board_bbox = [cx - r, cy - r, cx + r, cy + r]
    if not board_bbox:
        raise ValueError("board.json 缺少 board_bbox 与 board_circle，无法约束布局边界")
    board_bbox = [float(v) for v in board_bbox]
    bw = max(board_bbox[2] - board_bbox[0], 100)
    bh = max(board_bbox[3] - board_bbox[1], 100)

    models = _build_comp_models(board, intent)
    if not models:
        raise ValueError("board.json 中未包含任何器件")

    all_rules = list(intent.get("rules") or [])
    if dist_rules:
        all_rules.extend(dist_rules.get("rules") if isinstance(dist_rules, dict) else dist_rules)
    mech_holes = _extract_mech_holes(board, float((rules.get("pcb") or {}).get("routing", {}).get("mechanical_hole_min_drill_mm", 1.5)))
    nets = _infer_net_graph(board, intent)

    # 建邻接表用于弹簧引力拉近
    near_targets = defaultdict(list)
    apart_targets = defaultdict(list)
    def_near = float(pcfg.get("default_near_mm", 3))
    def_apart = float(pcfg.get("default_apart_mm", 15))
    for r in all_rules:
        ra = str(r.get("ref_a") or "").strip().upper()
        rb = str(r.get("ref_b") or "").strip().upper()
        if ra not in models or rb not in models:
            continue
        if str(r.get("type") or "").lower() == "near":
            near_targets[ra].append((rb, float(r.get("max_mm", def_near)) * MIL_PER_MM))
            near_targets[rb].append((ra, float(r.get("max_mm", def_near)) * MIL_PER_MM))
        elif str(r.get("type") or "").lower() == "apart":
            apart_targets[ra].append((rb, float(r.get("min_mm", def_apart)) * MIL_PER_MM))
            apart_targets[rb].append((ra, float(r.get("min_mm", def_apart)) * MIL_PER_MM))

    net_neighbors = defaultdict(set)
    for nrefs in nets.values():
        for a in nrefs:
            for b in nrefs:
                if a != b and a in models and b in models:
                    net_neighbors[a].add(b)

    movable = [ref for ref, m in sorted(models.items()) if not m["fixed"]]
    best_pos = None
    best_eval = None
    cand_summaries = []

    for ci in range(max(1, int(candidates))):
        rng = random.Random(int(seed) + ci * 997)
        pos = {}
        for ref, m in models.items():
            if m["fixed"]:
                pos[ref] = (m["cx"], m["cy"])
            elif ci == 0 and m["zone"] is None and m["edge"] is None:
                # 候选 0 保留当前板基线作为局部微调起点
                cx, cy = _clamp_to_board(m["cx"], m["cy"], m["w"], m["h"], board_bbox, board_circle, edge_mil, m["edge"])
                pos[ref] = (_snap(cx, grid_mil), _snap(cy, grid_mil))
            else:
                if m["zone"]:
                    _, zb = m["zone"]
                    zx0 = board_bbox[0] + zb[0] * bw
                    zy0 = board_bbox[1] + zb[1] * bh
                    zx1 = board_bbox[0] + zb[2] * bw
                    zy1 = board_bbox[1] + zb[3] * bh
                    cx = rng.uniform(zx0, zx1)
                    cy = rng.uniform(zy0, zy1)
                else:
                    cx = rng.uniform(board_bbox[0] + edge_mil, board_bbox[2] - edge_mil)
                    cy = rng.uniform(board_bbox[1] + edge_mil, board_bbox[3] - edge_mil)
                cx, cy = _clamp_to_board(cx, cy, m["w"], m["h"], board_bbox, board_circle, edge_mil, m["edge"])
                pos[ref] = (_snap(cx, grid_mil), _snap(cy, grid_mil))

        force_alpha = float(pcfg.get("force_alpha", 1 / 2))
        near_gain = float(pcfg.get("near_gain", 1.0))
        apart_gain = float(pcfg.get("apart_gain", 1.0))
        net_gain = float(pcfg.get("net_gain", 1 / 4))
        zone_gain = float(pcfg.get("zone_gain", 1 / 2))
        # 迭代力导向（near 强吸引 + apart 强排斥 + 网络弱吸引 + 分区拉回）与碰撞分离交替执行
        for step in range(45):
            alpha = force_alpha * (1.0 - step / 55)
            for ref in movable:
                m = models[ref]
                cx, cy = pos[ref]
                fx, fy = 0.0, 0.0
                for other, max_d in near_targets.get(ref, []):
                    ox, oy = pos[other]
                    dx, dy = ox - cx, oy - cy
                    dist = math.hypot(dx, dy)
                    target_d = max(max_d / 2 + (m["w"] + models[other]["w"]) / 2, 10)
                    if dist > target_d and dist > 1e-3:
                        fx += dx * near_gain
                        fy += dy * near_gain
                for other, min_d in apart_targets.get(ref, []):
                    ox, oy = pos[other]
                    dx, dy = cx - ox, cy - oy
                    dist = math.hypot(dx, dy)
                    need = min_d + (m["w"] + models[other]["w"]) / 2
                    if dist < need:
                        if dist < 1e-3:
                            dx, dy, dist = rng.uniform(-1, 1), rng.uniform(-1, 1), 1.0
                        push = (need - dist) * apart_gain
                        fx += (dx / dist) * push
                        fy += (dy / dist) * push
                nbs = net_neighbors.get(ref)
                if nbs:
                    mx = sum(pos[o][0] for o in nbs) / len(nbs)
                    my = sum(pos[o][1] for o in nbs) / len(nbs)
                    fx += (mx - cx) * net_gain
                    fy += (my - cy) * net_gain
                if m["zone"]:
                    _, zb = m["zone"]
                    zx0 = board_bbox[0] + zb[0] * bw
                    zy0 = board_bbox[1] + zb[1] * bh
                    zx1 = board_bbox[0] + zb[2] * bw
                    zy1 = board_bbox[1] + zb[3] * bh
                    if cx < zx0:
                        fx += (zx0 - cx) * zone_gain
                    elif cx > zx1:
                        fx -= (cx - zx1) * zone_gain
                    if cy < zy0:
                        fy += (zy0 - cy) * zone_gain
                    elif cy > zy1:
                        fy -= (cy - zy1) * zone_gain

                nx = cx + fx * alpha
                ny = cy + fy * alpha
                nx, ny = _clamp_to_board(nx, ny, m["w"], m["h"], board_bbox, board_circle, edge_mil, m["edge"])
                pos[ref] = (_snap(nx, grid_mil), _snap(ny, grid_mil))

            _separate_overlaps(models, pos, mech_holes, board_bbox, board_circle, gap_mil, edge_mil, grid_mil)

        ev = _evaluate_layout(models, pos, all_rules, nets, mech_holes, board_bbox, board_circle, gap_mil, edge_mil, overlap_tol_mil)
        cand_summaries.append({
            "candidate": ci,
            "score": ev["score"],
            "hard_violations": ev["hard_violations"],
            "hpwl_mm": ev["hpwl_mm"],
        })
        if best_eval is None or (ev["hard_violations"], ev["score"]) < (best_eval["hard_violations"], best_eval["score"]):
            best_eval = ev
            best_pos = dict(pos)

    placements = []
    for ref in sorted(models.keys()):
        m = models[ref]
        cx, cy = best_pos[ref]
        tx = round(cx + m["ox"], 3)
        ty = round(cy + m["oy"], 3)
        placements.append({
            "ref": ref,
            "id": m["id"],
            "layer": m["layer"],
            "fixed": m["fixed"],
            "from": [round(m["orig_x"], 3), round(m["orig_y"], 3)],
            "to": [tx, ty],
            "moved_mm": round(math.hypot(tx - m["orig_x"], ty - m["orig_y"]) / MIL_PER_MM, 3),
            "bbox": [round(v, 3) for v in _comp_rect(m, best_pos)],
        })

    status = "PASS" if best_eval["hard_violations"] == 0 else "BLOCK"
    return {
        "schema_version": 1,
        "status": status,
        "unit": "pcb_mil",
        "best_metrics": best_eval,
        "candidates": cand_summaries,
        "placements": placements,
    }


def _apply_pcb_placement_live(plan):
    tol = float(((load_rules().get("solver") or {}).get("pcb_placer") or {}).get("moved_tol_mm", 0))
    movable = [p for p in plan["placements"] if not p["fixed"] and p["moved_mm"] > tol]
    payload = json.dumps(movable)
    js = f"""
const d = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (!d || d.documentType !== {DOC_TYPE_PCB}) return {{ ok: false, error: '当前文档不是 PCB' }};
const moves = {payload};
const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
const byRef = {{}};
for (const c of comps) {{
  const ref = String((typeof c.getState_Designator === 'function' ? c.getState_Designator() : c.designator) || '').trim().toUpperCase();
  const id = typeof c.getState_PrimitiveId === 'function' ? c.getState_PrimitiveId() : c.primitiveId;
  if (ref && id) byRef[ref] = id;
}}
let moved = 0;
const missing = [];
for (const m of moves) {{
  const id = m.id || byRef[m.ref];
  if (!id) {{ missing.push(m.ref); continue; }}
  await eda.pcb_PrimitiveComponent.modify(id, {{ x: m.to[0], y: m.to[1] }});
  moved++;
}}
await eda.pcb_Document.save();
return {{ ok: true, moved, missing }};
"""
    return bc.execute(js)


def main(argv=None):
    _utf8()
    ap = argparse.ArgumentParser(description="PCB 确定性约束布局求解器（Best-of-N 零重叠 + near/apart + HPWL）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_sv = sub.add_parser("solve", help="求解无碰撞、满足距离约束的 PCB 布局方案")
    p_sv.add_argument("--board", required=True, help="pcb_routing_guard.py snapshot-board 导出的 board.json")
    p_sv.add_argument("--intent", help="布局意图 JSON（fixed/edges/zones/nets/rules）")
    p_sv.add_argument("--rules", help="可选：兼容 placement-rules.json（near/apart 距离约束）")
    p_sv.add_argument("--candidates", type=int, default=5, help="Best-of-N 候选数（默认 5）")
    p_sv.add_argument("--seed", type=int, default=42, help="确定性随机种子（默认 42）")
    p_sv.add_argument("--json-out", help="布局方案 JSON 输出路径")
    p_sv.add_argument("--apply", action="store_true", help="将求解结果写入当前 PCB 并保存（仅移动非固定器件）")
    p_sv.add_argument("--overwrite", action="store_true")

    a = ap.parse_args(argv)
    try:
        board = _load_json(a.board)
        intent = _load_json(a.intent) if a.intent else {}
        dist_rules = _load_json(a.rules) if a.rules else None
        plan = solve_pcb_placement(board, intent=intent, dist_rules=dist_rules, candidates=a.candidates, seed=a.seed)
        if a.json_out:
            _write_json(a.json_out, plan, overwrite=a.overwrite)
        m = plan["best_metrics"]
        print(
            f"PCB 约束布局求解｜状态 {plan['status']}｜候选 {len(plan['candidates'])} 选优｜"
            f"硬违例 {m['hard_violations']}（重叠 {m['overlap_count']} / 越界 {len(m['out_of_board'])} / "
            f"机械孔冲突 {len(m['hole_collisions'])} / 距离违例 {len(m['rule_violations'])}）｜HPWL {m['hpwl_mm']} mm"
        )
        if m["rule_violations"]:
            for rv in m["rule_violations"]:
                print(f"  [BLOCK] 规则 {rv['id']} ({rv['type']} {rv['ref_a']}↔{rv['ref_b']}): 实际 {rv['actual_mm']}mm vs 限制 {rv['limit_mm']}mm")
        if plan["status"] != "PASS":
            return 1
        if a.apply:
            res = _apply_pcb_placement_live(plan)
            print(f"  已写入 EDA：{json.dumps(res, ensure_ascii=False)}")
        return 0
    except (bc.BridgeError, ValueError, KeyError, TypeError, OSError, json.JSONDecodeError) as e:
        msg = str(e)
        print(msg if msg.startswith("BLOCKED:") else f"BLOCKED: {msg}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
