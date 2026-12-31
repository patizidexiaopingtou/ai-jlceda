#!/usr/bin/env python3
"""PCB 确定性密脚成束扇出与八方向（0°/45°/90°）障碍物 A* 寻路器（纯标准库，离线求解 + 手工图元写回）。

严格遵守 PC-09（绝不触碰任何客户端自动布线接口）、PC-10（跨层严格先孔后线）与 BR-03（分批 ≤ 15 段写入）。
直接消费 pcb_routing_guard.py snapshot-board 导出的 board.json，搜索空间原生禁止 <80° 锐角与
90° L 形直角，自动沿焊盘轴向居中直出并避开异网焊盘/走线/过孔/禁铺区/机械孔，支持多网顺序求解、
最小冲突拆线建议（Rip-up）与一键离线路由方案校验。

子命令：
  fanout  密脚 IC 同步成束阶梯扇出（按 e = p*(sqrt(2)-1) 错开 45° 外侧拐点，零锐角/零直角）
  route   双层/多层八方向障碍物 A* 寻路（支持多网批量、双层板底层割地惩罚、先孔后线与 --ripup 重排）

退出码：0 全部指定网络求解成功；1 存在无解/阻塞网络（附最小拆线冲突提示）；2 输入非法或 CLI 异常（BLOCKED）。
"""
import argparse
import heapq
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RULES_PATH = ROOT / "data" / "design-rules.json"
sys.path.insert(0, str(HERE))
import pcb_escape as escape
import cli_client as bc  # noqa: E402

DOC_TYPE_PCB = 3
MIL_PER_MM = 1000 / 25.4
SQRT2 = math.sqrt(2)

# 8 方向顺时针编码：相邻索引差 1（模 8）恰好为 45° 转向（135° 钝角），天然禁止直角(差2)与锐角(差3)！
DIRS_8 = [
    (1, 0),   # 0: E  (0°)
    (1, 1),   # 1: NE (45°)
    (0, 1),   # 2: N  (90°)
    (-1, 1),  # 3: NW (135°)
    (-1, 0),  # 4: W  (180°)
    (-1, -1), # 5: SW (225°)
    (0, -1),  # 6: S  (270°)
    (1, -1),  # 7: SE (315°)
]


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


# ───────────────────────── 1. 密脚成束同步阶梯扇出 ─────────────────────────

def generate_bus_fanout(pads, side, width_mil=None, gap_mil=None, exit_len_mil=None, diag_len_mil=None, tail_len_mil=None, layer=1, rules=None):
    """为排成一列的密脚生成同步成束阶梯扇出路径（零锐角、零直角、外侧 45° 拐点精确延后 e = p*(sqrt(2)-1)）。"""
    rcfg = ((rules or load_rules()).get("solver") or {}).get("pcb_router") or {}
    width_mil = float(rcfg.get("fanout_width_mil", 6) if width_mil is None else width_mil)
    gap_mil = float(rcfg.get("fanout_gap_mil", 6) if gap_mil is None else gap_mil)
    exit_len_mil = float(rcfg.get("fanout_exit_mil", 16) if exit_len_mil is None else exit_len_mil)
    diag_len_mil = float(rcfg.get("fanout_diag_mil", 24) if diag_len_mil is None else diag_len_mil)
    tail_len_mil = float(rcfg.get("fanout_tail_mil", 20) if tail_len_mil is None else tail_len_mil)
    diag_step_ratio = float(rcfg.get("fanout_diag_step_ratio", 1 / 2))
    min_seg_len = float(rcfg.get("min_seg_len_mil", 1 / 2))
    if len(pads) < 1:
        raise ValueError("fanout 需要至少 1 个焊盘")
    side = side.lower()
    if side not in ("up", "down", "left", "right"):
        raise ValueError("side 必须为 up/down/left/right")

    # 按垂直于出线方向的轴排序
    horiz_out = side in ("left", "right")
    ordered = sorted(pads, key=lambda p: float(p["y"]) if horiz_out else float(p["x"]))
    n = len(ordered)
    pitches = []
    for i in range(n - 1):
        d = abs(float(ordered[i + 1]["y"]) - float(ordered[i]["y"])) if horiz_out else abs(float(ordered[i + 1]["x"]) - float(ordered[i]["x"]))
        if d > 1e-3:
            pitches.append(d)
    min_pitch = min(pitches) if pitches else (width_mil + gap_mil)
    pitch_step = width_mil + gap_mil
    if min_pitch + 1e-3 < pitch_step:
        raise ValueError(f"焊盘最小节距 {min_pitch:.2f}mil < 线宽+间距 {pitch_step:.2f}mil，无法成束平行扇出")

    mid = (n - 1) / 2
    sign = 1.0 if side in ("right", "up") else -1.0
    tracks = []
    endpoints = []
    stagger_unit = pitch_step * (SQRT2 - 1.0)  # 外侧 45° 拐点延后量

    ordered = escape.pad_rules({"pad_centers": ordered})
    for i, pad in enumerate(ordered):
        allowed = pad["_dirs"]
        if allowed and {"right":0, "up":2, "left":4, "down":6}[side] not in allowed:
            raise ValueError(f"{pad.get('net')} 扇出方向 {side} 与焊盘出线约束冲突")
        px, py = float(pad["x"]), float(pad["y"])
        net = str(pad.get("net") or f"FAN_{i + 1}")
        offset_rank = abs(i - mid)
        # 居中引脚直出，两侧引脚对称向左右/上下 45° 展开成束，保证所有平行 45° 段净距 >= gap_mil
        spread_dir = 0.0 if abs(i - mid) < 1e-6 else (1.0 if i > mid else -1.0)
        # 外侧更远，拐点延后防止斜段挤压
        e_len = exit_len_mil + (n - 1 - int(round(offset_rank * 2))) * stagger_unit / 2
        pw, ph = escape.dimensions(pad, .0254)
        e_len = max(e_len, (pw if horiz_out else ph)/2 + width_mil/2)
        d_len = diag_len_mil + offset_rank * max(0.0, pitch_step * diag_step_ratio)
        if spread_dir == 0.0:
            if horiz_out:
                pts = [(px, py), (px + sign * (e_len + d_len + tail_len_mil), py)]
            else:
                pts = [(px, py), (px, py + sign * (e_len + d_len + tail_len_mil))]
        else:
            if horiz_out:
                p1 = (px + sign * e_len, py)
                p2 = (p1[0] + sign * d_len, p1[1] + spread_dir * d_len)
                p3 = (p2[0] + sign * tail_len_mil, p2[1])
            else:
                p1 = (px, py + sign * e_len)
                p2 = (p1[0] + spread_dir * d_len, p1[1] + sign * d_len)
                p3 = (p2[0], p2[1] + sign * tail_len_mil)
            pts = [(px, py), p1, p2, p3]

        for k in range(len(pts) - 1):
            x1, y1 = round(pts[k][0], 3), round(pts[k][1], 3)
            x2, y2 = round(pts[k + 1][0], 3), round(pts[k + 1][1], 3)
            if math.hypot(x2 - x1, y2 - y1) > min_seg_len:
                tracks.append({
                    "net": net,
                    "layer": int(layer),
                    "width_mil": float(width_mil),
                    "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                })
        endpoints.append({"net": net, "x": round(pts[-1][0], 3), "y": round(pts[-1][1], 3), "layer": int(layer)})

    return {
        "schema_version": 1,
        "status": "PASS",
        "unit": "pcb_mil",
        "summary": {
            "pad_count": n,
            "min_pitch_mil": round(min_pitch, 3),
            "stagger_e_mil": round(stagger_unit, 3),
            "track_count": len(tracks),
        },
        "endpoints": endpoints,
        "tracks": tracks,
        "vias": [],
    }


# ───────────────────────── 2. 八方向障碍物 A* 寻路器 ─────────────────────────

def _point_to_seg_dist(px, py, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 <= 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def positive(x):
    return type(x) in (int, float) and math.isfinite(x) and x > 0


def line_distance(a, b):
    """连续线段距离，包含采样点之间的交叉。"""
    def ends(s):
        return (s["x1"], s["y1"]), (s["x2"], s["y2"])
    def side(x, y, z):
        return (y[0]-x[0])*(z[1]-x[1]) - (y[1]-x[1])*(z[0]-x[0])
    p, q = ends(a)
    r, s = ends(b)
    if side(p, q, r)*side(p, q, s) < 0 and side(r, s, p)*side(r, s, q) < 0:
        return 0.0
    dist = _point_to_seg_dist
    return min(dist(*p, *r, *s), dist(*q, *r, *s), dist(*r, *p, *q), dist(*s, *p, *q))


def conflicts(board, plan, clearance, by_net=None):
    """检查新线、孔相对于已有和本批异网直线及过孔的实际净距。"""
    def copper(data, via_key):
        for t in data["tracks"]:
            if not positive(t["width_mil"]):
                raise ValueError("缺少真实线宽")
            yield t
        for v in data[via_key]:
            dia = v.get("outer_dia_mil") or v.get("dia_mil")
            if not positive(dia):
                raise ValueError("缺少过孔外径")
            yield dict(net=v.get("net"), layer=12, width_mil=dia,
                       x1=v["x"], y1=v["y"], x2=v["x"], y2=v["y"])
    seen = list(copper(board, "via_centers"))
    for t in copper(plan, "vias"):
        for old in seen:
            if t["net"] == old["net"]:
                continue
            if 12 not in (t["layer"], old["layer"]) and t["layer"] != old["layer"]:
                continue
            gap = line_distance(t, old) - (t["width_mil"] + old["width_mil"]) / 2
            if gap + 1e-6 < max(clearance, (by_net or {}).get(old["net"], 0)):
                yield {"net": t["net"], "other": old["net"], "gap_mil": round(gap, 4),
                       "at": [t["x1"], t["y1"], t["layer"]]}
                break
        seen.append(t)


def _pad_half_dims(pad):
    w = float(pad.get("width_mil") or 24)
    h = float(pad.get("height_mil") or 24)
    rot = int(round(float(pad.get("rotation") or 0))) % 180
    if 45 <= rot <= 135:
        w, h = h, w
    return max(w / 2, 4), max(h / 2, 4)


def _chamfer_right_angles(pts, chamfer_mil):
    """将任意 90° L 形直角替换为规范 45° 短切角（双 135° 钝角），彻底杜绝 RIGHT_ANGLE 硬阻断。"""
    if len(pts) < 3 or chamfer_mil <= 0:
        return pts
    out = [pts[0]]
    for i in range(1, len(pts) - 1):
        ax, ay = out[-1]
        bx, by = pts[i]
        cx, cy = pts[i + 1]
        v1x, v1y = bx - ax, by - ay
        v2x, v2y = cx - bx, cy - by
        l1 = math.hypot(v1x, v1y)
        l2 = math.hypot(v2x, v2y)
        if l1 < 1e-4 or l2 < 1e-4:
            continue
        cos_a = max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (l1 * l2)))
        # 两条相邻正交线呈 90° 时 dot≈0（cos_a 接近 0），切入 45° 倒角
        if abs(cos_a) < 1 / 5:
            d = min(float(chamfer_mil), l1 / 3, l2 / 3)
            if d >= 1.0:
                p1 = (round(bx - (v1x / l1) * d, 3), round(by - (v1y / l1) * d, 3))
                p2 = (round(bx + (v2x / l2) * d, 3), round(by + (v2y / l2) * d, 3))
                out.append(p1)
                out.append(p2)
                continue
        out.append((bx, by))
    out.append(pts[-1])
    return _merge_octilinear_points(out)


def _merge_octilinear_points(pts):
    """合并连续共线点，去除零碎阶梯与极短微段，严格保持 0°/45°/90° 方向。"""
    if len(pts) <= 2:
        return pts
    out = [pts[0]]
    for i in range(1, len(pts) - 1):
        ax, ay = out[-1]
        bx, by = pts[i]
        cx, cy = pts[i + 1]
        v1 = (bx - ax, by - ay)
        v2 = (cx - bx, cy - by)
        if math.hypot(*v1) < 1e-6:
            continue
        # 叉积为 0 且同向则共线可合并
        cross = v1[0] * v2[1] - v1[1] * v2[0]
        dot = v1[0] * v2[0] + v1[1] * v2[1]
        if abs(cross) < 1e-6 and dot > 0:
            continue
        out.append((bx, by))
    if math.hypot(pts[-1][0] - out[-1][0], pts[-1][1] - out[-1][1]) > 1e-6:
        out.append(pts[-1])
    return out


class ObstacleGrid:
    """按层维护精确膨胀后的栅格障碍物（区分网络与阻挡来源以支持 Rip-up 诊断）。"""

    def __init__(self, board, layers, grid_mil, edge_margin_mil=16, rcfg=None):
        self.layers = list(layers)
        self.grid = float(grid_mil)
        self.rcfg = rcfg or {}
        self.board_circle = board.get("board_circle")
        bb = board.get("board_bbox")
        if not bb and self.board_circle:
            cx, cy, r = float(self.board_circle["cx"]), float(self.board_circle["cy"]), float(self.board_circle["r"])
            bb = [cx - r, cy - r, cx + r, cy + r]
        if not bb:
            xs = [float(p["x"]) for p in (board.get("pad_centers") or []) if p.get("x") is not None]
            ys = [float(p["y"]) for p in (board.get("pad_centers") or []) if p.get("y") is not None]
            if not xs:
                raise ValueError("board.json 缺少板框与焊盘坐标")
            bb = [min(xs) - 100, min(ys) - 100, max(xs) + 100, max(ys) + 100]
        self.x0 = float(bb[0]) + edge_margin_mil
        self.y0 = float(bb[1]) + edge_margin_mil
        self.x1 = float(bb[2]) - edge_margin_mil
        self.y1 = float(bb[3]) - edge_margin_mil
        self.nx = max(2, int(math.ceil((self.x1 - self.x0) / self.grid)) + 1)
        self.ny = max(2, int(math.ceil((self.y1 - self.y0) / self.grid)) + 1)
        self.edge_margin_mil = edge_margin_mil
        self.board = board
        # 动态新布线段记录：[(net, layer, width_mil, x1, y1, x2, y2)]
        self.dynamic_tracks = []
        self.dynamic_vias = []

    def to_grid(self, x, y):
        return (
            int(round((float(x) - self.x0) / self.grid)),
            int(round((float(y) - self.y0) / self.grid)),
        )

    def to_world(self, ix, iy):
        return (round(self.x0 + ix * self.grid, 3), round(self.y0 + iy * self.grid, 3))

    def in_bounds(self, ix, iy):
        if ix < 0 or iy < 0 or ix >= self.nx or iy >= self.ny:
            return False
        if self.board_circle:
            wx, wy = self.to_world(ix, iy)
            r = float(self.board_circle["r"]) - self.edge_margin_mil
            return math.hypot(wx - float(self.board_circle["cx"]), wy - float(self.board_circle["cy"])) <= r
        return True

    def build_layer_blocks(self, target_net, trace_width_mil, clearance_mil, via_dia_mil):
        """为指定目标网络构建每层的走线禁区与过孔禁区，并记录阻挡网络来源。"""
        via_smd_min = float(self.rcfg.get("via_to_smd_min_mil", 6))
        pth_min = float(self.rcfg.get("pth_to_track_min_mil", 9))
        half_w = trace_width_mil / 2 + clearance_mil
        via_r = via_dia_mil / 2 + max(clearance_mil, via_smd_min)  # DFM 红线：VIA 距 SMD 焊盘 ≥ 6 mil
        # blocked[layer] = {(ix, iy): blocking_net_or_tag}
        blocked = {lyr: {} for lyr in self.layers}
        via_blocked = {}

        def mark_rect(lyr_list, rx0, ry0, rx1, ry1, inflate, tag, also_via=False, via_inf=None):
            ix0 = max(0, int(math.floor((rx0 - inflate - self.x0) / self.grid)))
            ix1 = min(self.nx - 1, int(math.ceil((rx1 + inflate - self.x0) / self.grid)))
            iy0 = max(0, int(math.floor((ry0 - inflate - self.y0) / self.grid)))
            iy1 = min(self.ny - 1, int(math.ceil((ry1 + inflate - self.y0) / self.grid)))
            for ix in range(ix0, ix1 + 1):
                for iy in range(iy0, iy1 + 1):
                    for lyr in lyr_list:
                        blocked[lyr][(ix, iy)] = tag
            if also_via:
                vi = via_inf if via_inf is not None else via_r
                vx0 = max(0, int(math.floor((rx0 - vi - self.x0) / self.grid)))
                vx1 = min(self.nx - 1, int(math.ceil((rx1 + vi - self.x0) / self.grid)))
                vy0 = max(0, int(math.floor((ry0 - vi - self.y0) / self.grid)))
                vy1 = min(self.ny - 1, int(math.ceil((ry1 + vi - self.y0) / self.grid)))
                for ix in range(vx0, vx1 + 1):
                    for iy in range(vy0, vy1 + 1):
                        via_blocked[(ix, iy)] = tag

        def mark_seg(lyr, x1, y1, x2, y2, seg_w, tag):
            if lyr not in blocked:
                return
            # 对角步的中点仍需保持间距，避免粗网格两条对角线在格心相交。
            rad = math.hypot(seg_w / 2 + half_w, self.grid / SQRT2)
            search_r = max(rad, seg_w / 2 + via_r)
            ix0 = max(0, int(math.floor((min(x1, x2) - search_r - self.x0) / self.grid)))
            ix1 = min(self.nx - 1, int(math.ceil((max(x1, x2) + search_r - self.x0) / self.grid)))
            iy0 = max(0, int(math.floor((min(y1, y2) - search_r - self.y0) / self.grid)))
            iy1 = min(self.ny - 1, int(math.ceil((max(y1, y2) + search_r - self.y0) / self.grid)))
            for ix in range(ix0, ix1 + 1):
                wx = self.x0 + ix * self.grid
                for iy in range(iy0, iy1 + 1):
                    wy = self.y0 + iy * self.grid
                    if _point_to_seg_dist(wx, wy, x1, y1, x2, y2) <= rad:
                        blocked[lyr][(ix, iy)] = tag
                    if _point_to_seg_dist(wx, wy, x1, y1, x2, y2) <= seg_w / 2 + via_r:
                        via_blocked[(ix, iy)] = tag

        # 1) 焊盘障碍（同网焊盘仍标记过孔禁区以防盘中孔 VIA_IN_SMD_PAD）
        for p in self.board.get("pad_centers") or []:
            px, py = p.get("x"), p.get("y")
            if px is None or py is None:
                continue
            hw, hh = _pad_half_dims(p)
            pnet = str(p.get("net") or "")
            is_th = bool(p.get("is_th")) or p.get("layer") == 12
            lyrs = self.layers if is_th else ([int(p["layer"])] if p.get("layer") in blocked else [])
            # DFM 红线：PTH 插件孔到走线 ≥ 9 mil
            extra_inf = max(half_w, trace_width_mil / 2 + pth_min) if is_th else half_w
            if pnet == target_net:
                # 不拦走线进同网焊盘，但禁止把过孔直接打在贴片焊盘上（防吸锡）
                mark_rect([], px - hw, py - hh, px + hw, py + hh, 0.0, f"PAD:{pnet}", also_via=True)
            else:
                mark_rect(lyrs, px - hw, py - hh, px + hw, py + hh, extra_inf, f"NET:{pnet or 'UNAMED_PAD'}", also_via=True)

        # 2) 无网机械孔（全层绝对禁区）
        for h in self.board.get("holes") or []:
            hx, hy = h.get("x"), h.get("y")
            if hx is None or hy is None:
                continue
            if str(h.get("net") or "") == target_net and h.get("kind") == "via":
                continue
            d = float(h.get("outer_dia_mil") or h.get("hole_dia_mil") or 20)
            r = d / 2
            if not str(h.get("net") or "").strip():
                r += pth_min
            mark_rect(self.layers, hx - r, hy - r, hx + r, hy + r, half_w, f"HOLE:{h.get('id')}", also_via=True)

        # 3) 已有过孔与动态过孔
        for v in list(self.board.get("via_centers") or []) + self.dynamic_vias:
            vnet = str(v.get("net") or "")
            if vnet == target_net:
                continue
            vx, vy = float(v["x"]), float(v["y"])
            r = float(v.get("outer_dia_mil") or v.get("dia") or via_dia_mil) / 2
            mark_rect(self.layers, vx - r, vy - r, vx + r, vy + r, half_w, f"NET:{vnet or 'VIA'}", also_via=True)

        # 4) 已有走线与动态走线
        all_tracks = list(self.board.get("tracks") or []) + self.dynamic_tracks
        for t in all_tracks:
            tnet = str(t.get("net") or "")
            if tnet == target_net:
                continue
            mark_seg(
                int(t["layer"]),
                float(t["x1"]), float(t["y1"]), float(t["x2"]), float(t["y2"]),
                float(t.get("width_mil") or self.rcfg.get("default_width_mil", 8)),
                f"NET:{tnet or 'TRACK'}",
            )

        # 5) 禁布区（prohibit_regions：先剥离 'L'/'R' 等多边形路径命令符，防偶数/奇数位错位致全板封死）
        for rg in self.board.get("prohibit_regions") or []:
            poly = rg.get("poly") or []
            nums = []
            i = 0
            while i < len(poly):
                item = poly[i]
                if isinstance(item, (int, float)):
                    nums.append(float(item))
                    i += 1
                elif isinstance(item, str):
                    # 'L' 后跟连续 (x,y)；'ARC' 后跟 (angle, x, y) 或圆弧参数，简单按数字提取前跳过控制字符
                    i += 1
                else:
                    i += 1
            xs = [nums[j] for j in range(0, len(nums) - 1, 2)]
            ys = [nums[j + 1] for j in range(0, len(nums) - 1, 2)]
            if len(xs) >= 2 and len(ys) >= 2:
                rlyr = int(rg.get("layer") or 12)
                lyrs = self.layers if rlyr == 12 else ([rlyr] if rlyr in blocked else [])
                if lyrs:
                    mark_rect(lyrs, min(xs), min(ys), max(xs), max(ys), half_w, f"KEEPOUT:{rg.get('name') or rg.get('id')}", also_via=True)

        for name, box, allowed_layers, hard in escape.zones(self.board):
            ls = self.layers if not allowed_layers else [ly for ly in self.layers if ly in allowed_layers]
            # 未确认的粗框有时含接脚。只让有端点的网络靠近粗框，实际禁区不豁免。
            if not hard and any(p.get("net")==target_net and escape.contains(box, p["x"], p["y"])
                                for p in self.board["pad_centers"]):
                continue
            mark_rect(ls, *box, half_w, f"BODY:{name}", also_via=True)

        return blocked, via_blocked


def _octile_h(ax, ay, bx, by):
    dx, dy = abs(ax - bx), abs(ay - by)
    return max(dx, dy) + (SQRT2 - 1.0) * min(dx, dy)


def _find_nearest_gnd_via_mm(x, y, board):
    best = None
    for v in board.get("via_centers") or []:
        if str(v.get("net") or "").upper() == "GND":
            d = math.hypot(float(v["x"]) - x, float(v["y"]) - y) / MIL_PER_MM
            if best is None or d < best:
                best = d
    for p in board.get("pad_centers") or []:
        if p.get("is_th") and str(p.get("net") or "").upper() == "GND":
            d = math.hypot(float(p["x"]) - x, float(p["y"]) - y) / MIL_PER_MM
            if best is None or d < best:
                best = d
    return round(best, 3) if best is not None else None


def _pad_center_exit_point(pad, target_xy, grid_mil):
    """生成贴片焊盘沿长轴正中直出点（消除 PAD_CORNER_EXIT 告警）。"""
    px, py = float(pad["x"]), float(pad["y"])
    hw, hh = _pad_half_dims(pad)
    dx, dy = target_xy[0] - px, target_xy[1] - py
    margin = max(6, grid_mil)
    allowed = pad.get("_dirs") or ()
    if allowed:
        k = max(allowed, key=lambda j: DIRS_8[j][0]*dx + DIRS_8[j][1]*dy)
        ux, uy = DIRS_8[k]
        return (round(px+ux*(hw+margin), 3), round(py+uy*(hh+margin), 3)), k
    if hw >= hh:
        # 水平长焊盘优先沿 X 轴两端居中出线（若目标正上下则沿 Y 轴）
        if abs(dx) >= abs(dy) / 2:
            sx = px + (hw + margin) * (1.0 if dx >= 0 else -1.0)
            return (round(sx, 3), round(py, 3)), (0 if dx >= 0 else 4)
        sy = py + (hh + margin) * (1.0 if dy >= 0 else -1.0)
        return (round(px, 3), round(sy, 3)), (2 if dy >= 0 else 6)
    if abs(dy) >= abs(dx) / 2:
        sy = py + (hh + margin) * (1.0 if dy >= 0 else -1.0)
        return (round(px, 3), round(sy, 3)), (2 if dy >= 0 else 6)
    sx = px + (hw + margin) * (1.0 if dx >= 0 else -1.0)
    return (round(sx, 3), round(py, 3)), (0 if dx >= 0 else 4)


def _route_two_points_astar(og, start_xy, start_lyr, goal_xy, goal_lyr, blocked, via_blocked,
                            start_dir=None, two_layer_gnd_protect=True, max_exp=60000):
    """八方向（0°/45°/90°）多层 A* 寻路，状态含进入方向，硬禁止锐角与 90° L 形尖直角。"""
    diag_pen = float(og.rcfg.get("diag_penalty", 1.0))
    turn_pen = float(og.rcfg.get("turn_penalty", 0))
    bot_pen = float(og.rcfg.get("bottom_layer_penalty", 1.5))
    via_cost = float(og.rcfg.get("via_cost", 18))
    layer_h = float(og.rcfg.get("layer_diff_h", 6))
    sgx, sgy = og.to_grid(*start_xy)
    ggx, ggy = og.to_grid(*goal_xy)
    if not og.in_bounds(sgx, sgy) or not og.in_bounds(ggx, ggy):
        return None, None, {"OUT_OF_BOARD"}

    for layer, cell in ((start_lyr, (sgx, sgy)), (goal_lyr, (ggx, ggy))):
        if cell in blocked[layer]:
            return None, None, {blocked[layer][cell]}

    init_d = start_dir if start_dir is not None else -1
    start_state = (sgx, sgy, start_lyr, init_d)
    pq = [(_octile_h(sgx, sgy, ggx, ggy), 0.0, sgx, sgy, start_lyr, init_d)]
    best = {start_state: 0.0}
    parent = {}
    blocking_hits = defaultdict(int)
    expansions = 0

    while pq and expansions < max_exp:
        _, gcost, x, y, lyr, prev_d = heapq.heappop(pq)
        st = (x, y, lyr, prev_d)
        if gcost > best.get(st, float("inf")) + 1e-9:
            continue
        if (x, y) == (ggx, ggy) and lyr == goal_lyr:
            # 回溯状态链
            chain = []
            cur = st
            while cur in parent:
                chain.append(cur)
                cur = parent[cur]
            chain.append(start_state)
            chain.reverse()
            return chain, [], set()
        expansions += 1

        # 1) 同层 8 方向移动（硬禁止锐角与 90° L 形直角：只允许 prev_d 或 prev_d ± 1！）
        for di, (dx, dy) in enumerate(DIRS_8):
            if prev_d != -1:
                diff = min((di - prev_d) % 8, (prev_d - di) % 8)
                if diff > 1:
                    continue  # diff==2 是 90° 直角，diff>=3 是锐角/折返，搜索空间直接硬禁止！
            nx, ny = x + dx, y + dy
            if not og.in_bounds(nx, ny):
                continue
            if (nx, ny) in blocked[lyr]:
                blocking_hits[blocked[lyr][(nx, ny)]] += 1
                continue
            is_diag = (di % 2 == 1)
            step = SQRT2 if is_diag else 1.0
            if is_diag:
                # 轻度惩罚长 45° 斜线，鼓励横平竖直主干 + 短 45° 切角
                step *= diag_pen
            if prev_d != -1 and prev_d != di:
                step += turn_pen
            if two_layer_gnd_protect and lyr == 2:
                # 双层板底层优先保留完整参考地平面，压抑底层长距走线
                step *= bot_pen
            nc = gcost + step
            nst = (nx, ny, lyr, di)
            if nc + 1e-9 < best.get(nst, float("inf")):
                best[nst] = nc
                parent[nst] = st
                h = _octile_h(nx, ny, ggx, ggy) + (layer_h if lyr != goal_lyr else 0.0)
                heapq.heappush(pq, (nc + h, nc, nx, ny, lyr, di))

        # 2) 跨层换层过孔（仅在非过孔禁区且距离起终点有一定距离处允许）
        if len(og.layers) > 1 and (x, y) not in via_blocked and (x, y) != (sgx, sgy) and (x, y) != (ggx, ggy):
            for nlyr in og.layers:
                if nlyr == lyr:
                    continue
                if (x, y) in blocked[nlyr]:
                    blocking_hits[blocked[nlyr][(x, y)]] += 1
                    continue
                nc = gcost + via_cost
                # 换层后方向重置为 -1（过孔中心可任意 45°/90° 重启）
                nst = (x, y, nlyr, -1)
                if nc + 1e-9 < best.get(nst, float("inf")):
                    best[nst] = nc
                    parent[nst] = st
                    h = _octile_h(x, y, ggx, ggy) + (layer_h if nlyr != goal_lyr else 0.0)
                    heapq.heappush(pq, (nc + h, nc, x, y, nlyr, -1))

    top_blockers = sorted(blocking_hits.items(), key=lambda kv: -kv[1])[:5]
    return None, None, {k for k, _ in top_blockers}


def _chain_to_primitives(og, chain, net, width_mil, via_dia_mil, via_drill_mil, pad_a, pad_b):
    """把 A* 格点状态链转换为干净的走线段与过孔（合并共线、接回焊盘中心直出）。"""
    tracks = []
    vias = []
    if not chain:
        return tracks, vias

    # 按层切分连续段
    layer_runs = []
    cur_lyr = chain[0][2]
    cur_pts = [og.to_world(chain[0][0], chain[0][1])]
    for i in range(1, len(chain)):
        x, y, lyr, _ = chain[i]
        wx, wy = og.to_world(x, y)
        if lyr != cur_lyr:
            layer_runs.append((cur_lyr, cur_pts))
            vias.append({
                "net": net,
                "x": wx,
                "y": wy,
                "dia_mil": float(via_dia_mil),
                "drill_mil": float(via_drill_mil),
                "from_layer": cur_lyr,
                "to_layer": lyr,
            })
            cur_lyr = lyr
            cur_pts = [(wx, wy)]
        else:
            cur_pts.append((wx, wy))
    layer_runs.append((cur_lyr, cur_pts))

    # 将栅格链两端接回实际焊盘中心
    pa_xy = (round(float(pad_a["x"]), 3), round(float(pad_a["y"]), 3))
    pb_xy = (round(float(pad_b["x"]), 3), round(float(pad_b["y"]), 3))

    def _connect_ortho_45(p_from, p_to):
        dx = p_to[0] - p_from[0]
        dy = p_to[1] - p_from[1]
        if abs(dx) < 1e-3 or abs(dy) < 1e-3 or abs(abs(dx) - abs(dy)) < 1e-2:
            return [p_from, p_to]
        # 拆成先正交后 45° 斜接，避免引入非 45° 斜线或尖直角
        m = min(abs(dx), abs(dy))
        if abs(dx) > abs(dy):
            mid = (round(p_to[0] - math.copysign(m, dx), 3), p_from[1])
        else:
            mid = (p_from[0], round(p_to[1] - math.copysign(m, dy), 3))
        return [p_from, mid, p_to]

    chamfer_mil = float(og.rcfg.get("chamfer_mil", 8))
    first_lyr, first_pts = layer_runs[0]
    # 栅格端点已由直出点吸附。由焊盘中心沿主轴出发再斜接到格点，
    # 避免“直出点→就近格点”的折返、微阶梯和锐角。终点反向同构。
    bridge_start = _connect_ortho_45(pa_xy, first_pts[0])
    layer_runs[0] = (first_lyr, bridge_start + first_pts[1:])
    last_lyr, last_pts = layer_runs[-1]
    bridge_end = _connect_ortho_45(pb_xy, last_pts[-1])
    layer_runs[-1] = (last_lyr, last_pts[:-1] + bridge_end[::-1])

    for lyr, pts in layer_runs:
        merged = _chamfer_right_angles(_merge_octilinear_points(pts), chamfer_mil=chamfer_mil)
        for i in range(len(merged) - 1):
            x1, y1 = round(merged[i][0], 3), round(merged[i][1], 3)
            x2, y2 = round(merged[i + 1][0], 3), round(merged[i + 1][1], 3)
            if (x1, y1) != (x2, y2):  # 不得过滤短段后留下断点
                tracks.append({
                    "net": net,
                    "layer": int(lyr),
                    "width_mil": float(width_mil),
                    "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                })
    return tracks, vias


def route_pcb_nets(board, net_specs, layers=(1, 2), grid_mil=None, default_width_mil=None,
                   clearance_mil=None, via_dia_mil=None, via_drill_mil=None, ripup=False, rules=None):
    """多网络确定性八方向障碍物寻路，支持最小冲突拆线（Rip-up）重排。"""
    all_rules = rules or load_rules()
    rcfg = ((all_rules.get("solver") or {}).get("pcb_router")) or {}
    rt_rules = (all_rules.get("pcb") or {}).get("routing") or {}
    grid_mil = float(rcfg.get("grid_mil", 10) if grid_mil is None else grid_mil)
    default_width_mil = float(rcfg.get("default_width_mil", 8) if default_width_mil is None else default_width_mil)
    clearance_mil = float(rcfg.get("clearance_mil", 6) if clearance_mil is None else clearance_mil)
    via_dia_mil = float(rcfg.get("via_dia_mil", 20) if via_dia_mil is None else via_dia_mil)
    via_drill_mil = float(rcfg.get("via_drill_mil", 12) if via_drill_mil is None else via_drill_mil)
    edge_margin_mil = float(rcfg.get("edge_margin_mil", 16))
    max_gnd_mm = float(rt_rules.get("max_signal_via_to_gnd_mm", 5))
    # 同一套方向规则用于生成候选和回读复核。
    pads_by_net = defaultdict(list)
    for p in escape.pad_rules(board):
        n = str(p.get("net") or "").strip()
        if n:
            pads_by_net[n].append(p)

    # 归一化网络规格列表
    specs = []
    for item in net_specs:
        if isinstance(item, str):
            specs.append({"net": item, "width_mil": default_width_mil})
        else:
            specs.append({
                "net": str(item["net"]).strip(),
                "width_mil": float(item.get("width_mil", default_width_mil)),
                "clearance_mil": float(item.get("clearance_mil", clearance_mil)),
            })
    if not specs:
        raise ValueError("未指定待布线网络")

    names = [sp["net"] for sp in specs]
    if len(set(names)) != len(names) or not all(n.strip() for n in names):
        raise ValueError("网络名为空或重复")
    if board.get("unit", "pcb_mil") != "pcb_mil":
        raise ValueError("寻路需要 pcb_mil 快照，请核对坐标单位")
    if not layers or len(set(layers)) != len(layers):
        raise ValueError("布线层为空或重复")
    sizes = [grid_mil, via_dia_mil, via_drill_mil, clearance_mil]
    sizes += [sp[k] for sp in specs for k in ("width_mil", "clearance_mil") if k in sp]
    if not all(math.isfinite(x) and x > 0 for x in sizes) or via_drill_mil >= via_dia_mil:
        raise ValueError("核对线宽、间距、栅格及过孔内外径")

    by_net = {s["net"]: s.get("clearance_mil", clearance_mil) for s in specs}

    def run_order(order_specs):
        og = ObstacleGrid(board, layers=layers, grid_mil=grid_mil, edge_margin_mil=edge_margin_mil, rcfg=rcfg)
        all_tracks = []
        all_vias = []
        per_net = []
        failed = []
        two_layer = set(layers) <= {1, 2}

        for sp in order_specs:
            net = sp["net"]
            w_mil = float(sp["width_mil"])
            clr_mil = float(sp.get("clearance_mil", clearance_mil))
            pads = pads_by_net.get(net) or []
            if len(pads) < 2:
                issue = {"net": net, "status": "BLOCKED", "blockers": [f"PAD_COUNT:{len(pads)}"],
                         "suggested_action": "核对板、快照与网名。单焊盘接铜或测试点须另按实际拓扑检查"}
                per_net.append(issue)
                failed.append(issue)
                continue
            if any(not (p.get("is_th") or p.get("layer") == 12 or p.get("layer") in layers) for p in pads):
                issue = {"net": net, "status": "BLOCKED", "blockers": ["PAD_LAYER"],
                         "suggested_action": "所选层无法接入该贴片焊盘，核实真实层号和允许层"}
                per_net.append(issue)
                failed.append(issue)
                continue

            blocked, via_blocked = og.build_layer_blocks(net, w_mil, clr_mil, via_dia_mil)
            # Prim 最小生成树顺序连接多端焊盘
            connected = [0]
            remaining = list(range(1, len(pads)))
            net_tracks = []
            net_vias = []
            net_blockers = set()
            ok = True

            while remaining:
                best_pair = None
                best_d = float("inf")
                for ci in connected:
                    for ri in remaining:
                        d = math.hypot(float(pads[ci]["x"]) - float(pads[ri]["x"]), float(pads[ci]["y"]) - float(pads[ri]["y"]))
                        if d < best_d:
                            best_d = d
                            best_pair = (ci, ri)
                ci, ri = best_pair
                pa, pb = pads[ci], pads[ri]
                la = layers[0] if (pa.get("is_th") or pa.get("layer") == 12) else int(pa["layer"])
                lb = layers[0] if (pb.get("is_th") or pb.get("layer") == 12) else int(pb["layer"])
                ex_a, dir_a = _pad_center_exit_point(pa, (float(pb["x"]), float(pb["y"])), grid_mil)
                ex_b, _ = _pad_center_exit_point(pb, (float(pa["x"]), float(pa["y"])), grid_mil)

                chain, _, blockers = _route_two_points_astar(
                    og, ex_a, la, ex_b, lb, blocked, via_blocked,
                    start_dir=dir_a, two_layer_gnd_protect=two_layer,
                )
                if chain is None and not (pa.get("_dirs") or pb.get("_dirs")):
                    # 只有未受方向约束的脚可退回中心格搜索
                    chain, _, blockers = _route_two_points_astar(
                        og, (float(pa["x"]), float(pa["y"])), la, (float(pb["x"]), float(pb["y"])), lb,
                        blocked, via_blocked, start_dir=None, two_layer_gnd_protect=two_layer,
                    )
                if chain is None:
                    ok = False
                    net_blockers |= blockers
                    break
                tks, vs = _chain_to_primitives(og, chain, net, w_mil, via_dia_mil, via_drill_mil, pa, pb)
                net_tracks.extend(tks)
                net_vias.extend(vs)
                connected.append(ri)
                remaining.remove(ri)

            if ok:
                obstacles = {"tracks": list(board.get("tracks") or []) + all_tracks,
                             "via_centers": list(board.get("via_centers") or []) + all_vias}
                hit = next(conflicts(obstacles, {"tracks": net_tracks, "vias": net_vias}, clr_mil, by_net), None)
                if hit:
                    ok = False
                    net_blockers.add(f"NET:{hit['other']}")
                    net_blockers.add(f"GAP_MIL:{hit['gap_mil']}@{hit['at']}")
            if ok:
                extra, _ = escape.check(board, net_tracks, net_vias)
                for issue in extra:
                    if issue["severity"] == "BLOCK":
                        ok = False
                        net_blockers.add(issue["code"] + ":" + issue["detail"])
            if ok and not net_tracks:
                ok = False
                net_blockers.add("NO_TRACKS")
            if ok:
                # 评估换层过孔的回流地孔距离
                via_notes = []
                for v in net_vias:
                    gnd_d = _find_nearest_gnd_via_mm(v["x"], v["y"], board)
                    v["nearest_gnd_mm"] = gnd_d
                    if gnd_d is None or gnd_d > max_gnd_mm:
                        via_notes.append(f"过孔({v['x']},{v['y']}) 附近 {max_gnd_mm}mm 内未找到名为 GND 的孔，先查实际参考域与实铜，禁止跨域补孔")
                length_mm = sum(math.hypot(t["x2"] - t["x1"], t["y2"] - t["y1"]) for t in net_tracks) / MIL_PER_MM
                og.dynamic_tracks.extend(net_tracks)
                og.dynamic_vias.extend(net_vias)
                all_tracks.extend(net_tracks)
                all_vias.extend(net_vias)
                per_net.append({
                    "net": net, "status": "ROUTED", "segments": len(net_tracks),
                    "vias": len(net_vias), "length_mm": round(length_mm, 2), "via_notes": via_notes,
                })
            else:
                ripup_cands = sorted(b.split(":", 1)[1] for b in net_blockers if b.startswith("NET:"))
                failed.append({"net": net, "blockers": sorted(net_blockers), "ripup_candidates": ripup_cands})
                per_net.append({
                    "net": net, "status": "BLOCKED",
                    "blockers": sorted(net_blockers),
                    "ripup_candidates": ripup_cands,
                    "suggested_action": (
                        f"通道受阻，建议优先拆线/延后重排 {ripup_cands} 后先布 {net}，或扩大通道间距"
                        if ripup_cands else f"通道被焊盘/机械孔/禁布区完全封死，请微调相关器件布局后再布 {net}"
                    ),
                })

        return {
            "routed_count": sum(1 for x in per_net if x["status"] == "ROUTED"),
            "failed_count": len(failed),
            "via_count": len(all_vias),
            "tracks": all_tracks,
            "vias": all_vias,
            "per_net": per_net,
            "failed": failed,
        }

    best_res = run_order(specs)
    # 若开启 --ripup 且存在阻塞网络，把阻塞网络提到最前重试最多 3 轮（确定性 Rip-up & Reroute）
    if ripup and best_res["failed_count"] > 0 and len(specs) > 1:
        cur_order = list(specs)
        for _ in range(min(3, len(specs))):
            failed_names = {f["net"] for f in best_res["failed"]}
            next_order = [s for s in cur_order if s["net"] in failed_names] + [s for s in cur_order if s["net"] not in failed_names]
            if [s["net"] for s in next_order] == [s["net"] for s in cur_order]:
                break
            cand = run_order(next_order)
            cur_order = next_order
            if (cand["failed_count"], cand["via_count"]) < (best_res["failed_count"], best_res["via_count"]):
                best_res = cand
            if best_res["failed_count"] == 0:
                break

    status = "PASS" if best_res["failed_count"] == 0 else "BLOCK"
    escape_findings, scope = escape.check(board, best_res["tracks"], best_res["vias"])
    return {
        "schema_version": 1,
        "status": status,
        "unit": "pcb_mil",
        "layers": list(layers),
        "grid_mil": grid_mil,
        "summary": {
            "requested_nets": len(specs),
            "routed_nets": best_res["routed_count"],
            "failed_nets": best_res["failed_count"],
            "track_segments": len(best_res["tracks"]),
            "via_count": len(best_res["vias"]),
        },
        "per_net": best_res["per_net"],
        "escape_scope": scope, "escape_findings": escape_findings,
        "vias": best_res["vias"],
        "tracks": best_res["tracks"],
    }


def _apply_pcb_routes_live(plan, batch_size=15):
    """严格遵守 PC-10（先孔后线）与 BR-03（分批 ≤ 15 段）写入 EDA。"""
    if plan.get("status") != "PASS" or plan.get("escape_findings"):
        raise ValueError("有出线或穿线疑点，先核本体范围、端头方向并重新求解")
    vias = plan.get("vias") or []
    tracks = plan.get("tracks") or []
    created_vias = 0
    created_tracks = 0

    # 1) PC-10：先建全部过孔
    for i in range(0, len(vias), batch_size):
        chunk = json.dumps(vias[i:i + batch_size])
        js = f"""
const d = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (!d || d.documentType !== {DOC_TYPE_PCB}) return {{ ok: false, error: '当前文档不是 PCB' }};
const vs = {chunk};
let n = 0;
for (const v of vs) {{
  await eda.pcb_PrimitiveVia.create(v.net, v.x, v.y, v.drill_mil, v.dia_mil);
  n++;
}}
return {{ ok: true, count: n }};
"""
        r = bc.execute(js)
        if not isinstance(r, dict) or not r.get("ok"):
            raise bc.BridgeError(f"写入过孔批次失败：{r}")
        created_vias += int(r.get("count", 0))

    # 2) 再分批写入走线（BR-03 单批 <= 15 段）
    for i in range(0, len(tracks), batch_size):
        chunk = json.dumps(tracks[i:i + batch_size])
        js = f"""
const d = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (!d || d.documentType !== {DOC_TYPE_PCB}) return {{ ok: false, error: '当前文档不是 PCB' }};
const tks = {chunk};
let n = 0;
for (const t of tks) {{
  await eda.pcb_PrimitiveLine.create(t.net, t.layer, t.x1, t.y1, t.x2, t.y2, t.width_mil);
  n++;
}}
return {{ ok: true, count: n }};
"""
        r = bc.execute(js)
        if not isinstance(r, dict) or not r.get("ok"):
            raise bc.BridgeError(f"写入走线批次失败：{r}")
        created_tracks += int(r.get("count", 0))

    bc.execute("await eda.pcb_Document.save(); return { ok: true };")
    return {"ok": True, "created_vias": created_vias, "created_tracks": created_tracks}


def main(argv=None):
    _utf8()
    ap = argparse.ArgumentParser(description="PCB 确定性密脚成束扇出与八方向障碍物 A* 寻路器（离线求解 + 手工图元写回）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_fo = sub.add_parser("fanout", help="密脚成束阶梯扇出（零锐角/零直角/外侧延后 e=p*(sqrt(2)-1)）")
    p_fo.add_argument("--pads", required=True, help="焊盘坐标数组 JSON（[{net,x,y}, ...]）")
    p_fo.add_argument("--side", required=True, choices=["up", "down", "left", "right"], help="扇出方向")
    p_fo.add_argument("--width-mil", type=float, default=None)
    p_fo.add_argument("--gap-mil", type=float, default=None)
    p_fo.add_argument("--exit-mil", type=float, default=None)
    p_fo.add_argument("--diag-mil", type=float, default=None)
    p_fo.add_argument("--tail-mil", type=float, default=None)
    p_fo.add_argument("--layer", type=int, default=1)
    p_fo.add_argument("--json-out", help="扇出方案 JSON 输出路径")
    p_fo.add_argument("--board", help="写入扇出前用于核对真实焊盘和本体禁区的全板快照")
    p_fo.add_argument("--apply", action="store_true", help="经内置 CLI 写入当前 PCB")
    p_fo.add_argument("--overwrite", action="store_true")

    p_rt = sub.add_parser("route", help="多网络八方向（0°/45°/90°）障碍物 A* 寻路")
    p_rt.add_argument("--board", required=True, help="pcb_routing_guard.py snapshot-board 导出的 board.json")
    p_rt.add_argument("--nets", help="逗号分隔的网络名列表（如 SPI_CLK,SPI_MOSI,SPI_MISO）")
    p_rt.add_argument("--plan", help="网络规格 JSON（[{net, width_mil, clearance_mil}, ...]）")
    p_rt.add_argument("--layers", default="1,2", help="可用布线层 ID 列表（默认 1,2）")
    p_rt.add_argument("--grid-mil", type=float, default=None, help="障碍物搜索栅格步长（mil，默认读 design-rules.json）")
    p_rt.add_argument("--width-mil", type=float, default=None, help="默认线宽（mil，默认读 design-rules.json）")
    p_rt.add_argument("--clearance-mil", type=float, default=None, help="最小铜间距（mil，默认读 design-rules.json）")
    p_rt.add_argument("--via-dia-mil", type=float, default=None, help="过孔外径（mil，默认读 design-rules.json）")
    p_rt.add_argument("--via-drill-mil", type=float, default=None, help="过孔钻径（mil，默认读 design-rules.json）")
    p_rt.add_argument("--ripup", action="store_true", help="遇阻时自动触发确定性最小冲突重排（Rip-up & Reroute）")
    p_rt.add_argument("--json-out", help="走线/过孔方案 JSON 输出路径")
    p_rt.add_argument("--apply", action="store_true", help="按 PC-10 先孔后线 + BR-03 分批写入当前 PCB")
    p_rt.add_argument("--overwrite", action="store_true")

    a = ap.parse_args(argv)
    try:
        if a.cmd == "fanout":
            pads = _load_json(a.pads)
            if isinstance(pads, dict):
                pads = pads.get("pads") or []
            plan = generate_bus_fanout(
                pads, side=a.side, width_mil=a.width_mil, gap_mil=a.gap_mil,
                exit_len_mil=a.exit_mil, diag_len_mil=a.diag_mil, tail_len_mil=a.tail_mil, layer=a.layer,
            )
            if a.apply and not a.board:
                raise ValueError("扇出写入需 --board 全板快照核实出线方向与本体禁区")
            if a.board:
                board = _load_json(a.board)
                if board.get("unit") != "pcb_mil":
                    raise ValueError("扇出核查需 pcb_mil 快照")
                for p in pads:
                    if not p.get("net") or not any(q.get("net") == p.get("net") and q.get("layer") == a.layer
                               and (p["x"], p["y"]) == (q["x"], q["y"]) for q in board["pad_centers"]):
                        raise ValueError("扇出焊盘与真实快照不符")
                findings, scope = escape.check(board, plan["tracks"], [])
                plan.update(escape_scope=scope, escape_findings=findings)
                if any(x["severity"] == "BLOCK" for x in findings):
                    plan["status"] = "BLOCK"
            if a.json_out:
                _write_json(a.json_out, plan, overwrite=a.overwrite)
            if plan["status"] == "BLOCK":
                print(plan["escape_findings"][:5])
                return 1
            s = plan["summary"]
            print(f"密脚成束扇出｜状态 PASS｜焊盘 {s['pad_count']}｜最小节距 {s['min_pitch_mil']}mil｜"
                  f"外侧延后 e={s['stagger_e_mil']}mil｜生成线段 {s['track_count']}")
            for finding in plan.get("escape_findings", [])[:8]:
                print("  [REVIEW]", finding)
            if a.apply:
                res = _apply_pcb_routes_live(plan)
                print(f"  已写入 EDA：{json.dumps(res, ensure_ascii=False)}")
            return 0

        if a.cmd == "route":
            board = _load_json(a.board)
            layers = [int(x.strip()) for x in a.layers.split(",") if x.strip()]
            if a.plan:
                raw_p = _load_json(a.plan)
                specs = raw_p.get("nets") if isinstance(raw_p, dict) else raw_p
            elif a.nets:
                specs = [n.strip() for n in a.nets.split(",") if n.strip()]
            else:
                raise ValueError("必须提供 --nets 或 --plan")
            plan = route_pcb_nets(
                board, specs, layers=layers, grid_mil=a.grid_mil,
                default_width_mil=a.width_mil, clearance_mil=a.clearance_mil,
                via_dia_mil=a.via_dia_mil, via_drill_mil=a.via_drill_mil, ripup=a.ripup,
            )
            if a.json_out:
                _write_json(a.json_out, plan, overwrite=a.overwrite)
            s = plan["summary"]
            print(
                f"PCB 八方向避障寻路｜状态 {plan['status']}｜成功 {s['routed_nets']}/{s['requested_nets']}｜"
                f"失败 {s['failed_nets']}｜走线段 {s['track_segments']}｜过孔 {s['via_count']}"
            )
            for item in plan["per_net"]:
                if item["status"] == "ROUTED":
                    print(f"  [PASS] {item['net']}: {item['segments']} 段, {item['vias']} 孔, 长度≈{item['length_mm']}mm")
                elif item["status"] == "BLOCKED":
                    print(f"  [BLOCK] {item['net']}: 受阻于 {item['blockers']} → {item['suggested_action']}")
                else:
                    print(f"  [SKIP] {item['net']}: {item.get('reason')}")
            if plan["status"] != "PASS":
                return 1
            for finding in plan.get("escape_findings", [])[:8]:
                print("  [REVIEW]", finding)
            if a.apply:
                res = _apply_pcb_routes_live(plan)
                print(f"  已按 PC-10(先孔后线) 写入 EDA：{json.dumps(res, ensure_ascii=False)}")
            return 0
    except (bc.BridgeError, ValueError, KeyError, TypeError, OSError, IndexError, AttributeError, ArithmeticError) as e:
        msg = str(e)
        print(msg if msg.startswith("BLOCKED:") else f"BLOCKED: {msg}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
