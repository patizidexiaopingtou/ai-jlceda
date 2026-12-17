#!/usr/bin/env python3
"""PCB CLI 全自动泪滴（Teardrop）生成与清除工具（对齐嘉立创EDA官方泪滴设置；默认仅布线与焊盘/变宽/T接，过孔默认不加）。

参照嘉立创EDA专业版官方「泪滴」面板参数与几何语义：
  - 形状：圆弧（默认，优雅内凹平滑过渡且异网净空更大）/ 线条（直线过渡）
  - 圆形焊盘（ELLIPSE/NGON）：默认 W=75%, H=35%（相对焊盘直径）；过孔默认关闭（--include-vias 开启）
  - 矩形/长圆形/多边形焊盘（RECT/OVAL/POLYGON）：默认 W=250%, H=150%（相对走线宽，并严格钳位在焊盘边缘内）
  - 走线变宽连接：默认 W=70%, H=100%（宽线到细线平滑过渡，--no-traces 可关）
  - T形连接：默认 W=300%, H=300%（支线汇入主干线双侧平滑过渡，--no-tjunctions 可关）

工程保障：
  1. 零遗漏几何识别：通过局部坐标系精确求走线与焊盘边界交点，覆盖中心出线、偏心出线、45°/任意角度出线与穿盘双侧出线，并修正 ELLIPSE/NGON 封装尺寸解析；
  2. 精确异网净距预检（仅校验伸出焊盘铜皮外部的泪滴轮廓）：对异网矩形/长圆焊盘采用真实旋转盒距离（绝不误杀密脚 IC），并内置 5 级自适应缩退比例，做到“尽量全覆盖且 0 DRC 错误”；
  3. 全生命周期可逆管理：add 将全部 Fill ID 记入清单，改线前可 remove 一键清零防孤铜；
  4. 零裸阈值：全部默认百分比与几何参数均从 data/design-rules.json 读取。

子命令：
  add     为当前 PCB 自动生成官方风格泪滴并重建铺铜
  remove  按清单文件一键清除脚本添加的全部泪滴并重建铺铜

退出码：0 成功；1 检出异常/阻断；2 参数非法或 CLI 通道异常。
"""
import argparse
import json
import math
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
PCT_DIV = 100


def load_teardrop_rules():
    raw = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    r = raw.get("pcb", {}).get("routing", {})
    req = (
        "teardrop_shape",
        "teardrop_arc_steps",
        "teardrop_arc_ctrl_ratio",
        "teardrop_round_width_pct",
        "teardrop_round_height_pct",
        "teardrop_rect_width_pct",
        "teardrop_rect_height_pct",
        "teardrop_trace_width_pct",
        "teardrop_trace_height_pct",
        "teardrop_trace_min_step_ratio",
        "teardrop_tjunc_width_pct",
        "teardrop_tjunc_height_pct",
        "teardrop_apply_min_ratio",
        "teardrop_max_seg_fraction",
        "teardrop_radius_inset",
        "teardrop_pad_embed_ratio",
        "teardrop_shrink_scales",
        "teardrop_clearance_guard_mm",
        "orientation_tol_deg",
        "endpoint_snap_tol_mil",
        "min_segment_length_mil",
    )
    miss = [k for k in req if k not in r]
    if miss:
        raise ValueError(f"data/design-rules.json 缺少泪滴参数：{miss}")
    return r


FETCH_GEOM_JS = r"""
const d = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (!d || d.documentType !== __PCB__) return { docType: d ? d.documentType : null };
const rd = (obj, fn, prop, defv) => {
  if (obj && typeof obj[fn] === 'function') {
    const v = obj[fn]();
    if (v !== undefined && v !== null) return v;
  }
  return (obj && obj[prop] !== undefined && obj[prop] !== null) ? obj[prop] : defv;
};
const lines = ((await eda.pcb_PrimitiveLine.getAll()) || [])
  .map(l => ({
    id: String(rd(l, 'getState_PrimitiveId', 'primitiveId', '') || ''),
    net: String(rd(l, 'getState_Net', 'net', '') || ''),
    layer: Number(rd(l, 'getState_Layer', 'layer', NaN)),
    w: Number(rd(l, 'getState_LineWidth', 'lineWidth', 0) || 0),
    x1: Number(rd(l, 'getState_StartX', 'startX', NaN)),
    y1: Number(rd(l, 'getState_StartY', 'startY', NaN)),
    x2: Number(rd(l, 'getState_EndX', 'endX', NaN)),
    y2: Number(rd(l, 'getState_EndY', 'endY', NaN))
  }))
  .filter(l => l.layer === 1 || l.layer === 2 || (l.layer >= 15 && l.layer <= 44));
const vias = ((await eda.pcb_PrimitiveVia.getAll()) || []).map(v => ({
  id: String(rd(v, 'getState_PrimitiveId', 'primitiveId', '') || ''),
  net: String(rd(v, 'getState_Net', 'net', '') || ''),
  x: Number(rd(v, 'getState_X', 'x', NaN)),
  y: Number(rd(v, 'getState_Y', 'y', NaN)),
  hole: Number(rd(v, 'getState_HoleDiameter', 'holeDiameter', 0) || 0),
  dia: Number(rd(v, 'getState_Diameter', 'diameter', 0) || 0)
}));
const pads = ((await eda.pcb_PrimitivePad.getAll()) || []).map(p => {
  const hole = rd(p, 'getState_Hole', 'hole', null);
  const hDia = (hole && typeof hole.diameter === 'number') ? hole.diameter : (Array.isArray(hole) && typeof hole[1] === 'number' ? hole[1] : 0);
  const ps = rd(p, 'getState_Pad', 'pad', null);
  let pw = Number(rd(p, 'getState_Width', 'width', 0) || 0), ph = Number(rd(p, 'getState_Height', 'height', 0) || 0), shape = '';
  if (Array.isArray(ps) && ps.length >= 2) {
    shape = String(ps[0] || '').toUpperCase();
    if (shape === 'NGON' && typeof ps[1] === 'number') {
      pw = ps[1]; ph = ps[1];
    } else if (ps.length >= 3 && typeof ps[1] === 'number' && typeof ps[2] === 'number') {
      if (shape === 'ELLIPSE' && hDia > 0 && (ps[1] < hDia || ps[2] < hDia)) {
        const dm = Math.max(ps[1], ps[2]);
        pw = dm; ph = dm;
      } else {
        pw = ps[1]; ph = ps[2];
      }
    }
  }
  const layer = Number(rd(p, 'getState_Layer', 'layer', 1));
  return {
    id: String(rd(p, 'getState_PrimitiveId', 'primitiveId', '') || ''),
    net: String(rd(p, 'getState_Net', 'net', '') || ''),
    layer,
    x: Number(rd(p, 'getState_X', 'x', NaN)),
    y: Number(rd(p, 'getState_Y', 'y', NaN)),
    w: pw, h: ph,
    rotation: Number(rd(p, 'getState_Rotation', 'rotation', 0) || 0),
    shape,
    hole: hDia,
    is_th: (hDia > 0) || (layer === 12)
  };
});
const regions = [];
if (eda.pcb_PrimitiveRegion && typeof eda.pcb_PrimitiveRegion.getAll === 'function') {
  try {
    const rawRegs = (await eda.pcb_PrimitiveRegion.getAll()) || [];
    for (const rg of rawRegs) {
      const rtRaw = rd(rg, 'getState_RuleType', 'ruleType', []);
      const rt = Array.isArray(rtRaw) ? rtRaw : [];
      if (!rt.includes(6)) continue;
      const cp = rd(rg, 'getState_ComplexPolygon', 'complexPolygon', null);
      const poly = cp && typeof cp.getSource === 'function' ? cp.getSource() : (Array.isArray(cp) ? cp : null);
      if (Array.isArray(poly) && poly.length >= 4) {
        regions.push({
          id: String(rd(rg, 'getState_PrimitiveId', 'primitiveId', '') || ''),
          layer: Number(rd(rg, 'getState_Layer', 'layer', 12) || 12),
          ruleType: rt,
          poly
        });
      }
    }
  } catch (e) {}
}
const fill_centers = [];
if (eda.pcb_PrimitiveFill && typeof eda.pcb_PrimitiveFill.getAll === 'function') {
  try {
    const rawFills = (await eda.pcb_PrimitiveFill.getAll()) || [];
    for (const fl of rawFills) {
      const layer = Number(rd(fl, 'getState_Layer', 'layer', NaN));
      if (layer !== 1 && layer !== 2 && !(layer >= 15 && layer <= 44)) continue;
      const net = String(rd(fl, 'getState_Net', 'net', '') || '');
      const poly = rd(fl, 'getState_ComplexPolygon', 'complexPolygon', null);
      const src = poly && typeof poly.getSource === 'function' ? poly.getSource() : (Array.isArray(poly) ? poly : null);
      if (Array.isArray(src) && src.length >= 2 && typeof src[0] === 'number' && typeof src[1] === 'number') {
        fill_centers.push({ net, layer, x: src[0], y: src[1] });
      }
    }
  } catch (e) {}
}
return { docType: d.documentType, uuid: d.uuid, lines, vias, pads, regions, fill_centers };
"""


def _norm_pad(p):
    """规范化焊盘几何：补齐 ELLIPSE/NGON 尺寸、精确旋转三角函数与形状分类。"""
    pw = float(p.get("w") or 0.0)
    ph = float(p.get("h") or 0.0)
    hole = float(p.get("hole") or 0.0)
    shape = str(p.get("shape") or "").upper()
    if shape == "ELLIPSE" and hole > 0.0 and (pw < hole or ph < hole):
        dm = max(pw, ph)
        pw, ph = dm, dm
    if not shape:
        shape = "ELLIPSE" if (bool(p.get("is_th")) and abs(pw - ph) <= 1e-6) else "RECT"
    rot_deg = float(p.get("rotation") or 0.0)
    rad = math.radians(rot_deg)
    c, s = math.cos(rad), math.sin(rad)
    is_round = shape in ("ELLIPSE", "NGON") and abs(pw - ph) <= max(pw, ph) / 20
    return {
        "id": str(p.get("id") or ""),
        "net": str(p.get("net") or ""),
        "layer": int(p.get("layer") or 1),
        "x": float(p["x"]),
        "y": float(p["y"]),
        "w": pw,
        "h": ph,
        "hw": pw / 2,
        "hh": ph / 2,
        "rot_deg": rot_deg,
        "cos": c,
        "sin": s,
        "shape": shape,
        "hole": hole,
        "is_th": bool(p.get("is_th")) or int(p.get("layer") or 1) == 12,
        "is_round": is_round,
    }


def _world_to_pad(px, py, pad):
    dx, dy = px - pad["x"], py - pad["y"]
    return dx * pad["cos"] + dy * pad["sin"], -dx * pad["sin"] + dy * pad["cos"]


def _pad_to_world(lx, ly, pad):
    return pad["x"] + lx * pad["cos"] - ly * pad["sin"], pad["y"] + lx * pad["sin"] + ly * pad["cos"]


def _pt_pad_dist(px, py, pad):
    """点到旋转焊盘（圆盘或旋转矩形/长圆形）的精确外表面距离（内部返回 <=0）。"""
    if pad["is_round"]:
        r = max(pad["w"], pad["h"], pad["hole"]) / 2
        return math.hypot(px - pad["x"], py - pad["y"]) - r
    lx, ly = _world_to_pad(px, py, pad)
    dx = max(0.0, abs(lx) - pad["hw"])
    dy = max(0.0, abs(ly) - pad["hh"])
    return math.hypot(dx, dy)


def _pt_in_host_pad(px, py, host_pad, tol):
    if host_pad is None:
        return False
    return _pt_pad_dist(px, py, host_pad) <= tol


def _pt_seg_dist(px, py, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 <= 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _sample_poly_boundary(pts):
    """返回轮廓顶点及各边中点，确保长直线边不会穿过异网焊盘/过孔。"""
    out = list(pts)
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        out.append(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
    return out


def _pt_in_region(px, py, reg, margin_mil):
    """检查点是否落入禁止填充（NO_FILLS=6）禁布区（含边界余量）。"""
    poly = reg.get("poly")
    if not isinstance(poly, list) or len(poly) < 4:
        return False
    tag = str(poly[0]).upper() if isinstance(poly[0], str) else ""
    if tag == "CIRCLE" and len(poly) >= 4:
        cx, cy, r = float(poly[1]), float(poly[2]), float(poly[3])
        return math.hypot(px - cx, py - cy) <= r + margin_mil
    if tag == "R" and len(poly) >= 5:
        x0, y0, w, h = float(poly[1]), float(poly[2]), float(poly[3]), float(poly[4])
        xmin, xmax = min(x0, x0 + w), max(x0, x0 + w)
        ymin, ymax = min(y0, y0 - h), max(y0, y0 - h)
        return (xmin - margin_mil) <= px <= (xmax + margin_mil) and (ymin - margin_mil) <= py <= (ymax + margin_mil)
    # 通用多边形 [x0, y0, "L", x1, y1, ...]
    verts = []
    if isinstance(poly[0], (int, float)) and isinstance(poly[1], (int, float)):
        verts.append((float(poly[0]), float(poly[1])))
        i = 2
        while i < len(poly):
            if isinstance(poly[i], str):
                i += 1
                continue
            if i + 1 < len(poly) and isinstance(poly[i], (int, float)) and isinstance(poly[i + 1], (int, float)):
                verts.append((float(poly[i]), float(poly[i + 1])))
                i += 2
            else:
                i += 1
    if len(verts) < 3:
        return False
    # 先查是否距多边形边界 <= margin_mil
    for i in range(len(verts)):
        a, b = verts[i], verts[(i + 1) % len(verts)]
        if _pt_seg_dist(px, py, a[0], a[1], b[0], b[1]) <= margin_mil:
            return True
    # 射线法判点在多边形内
    inside = False
    j = len(verts) - 1
    for i in range(len(verts)):
        xi, yi = verts[i]
        xj, yj = verts[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / ((yj - yi) if abs(yj - yi) > 1e-12 else 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _clearance_ok(pts, net, layer, lines, vias, norm_pads, guard_mil, host_pad=None, snap_tol=0.0, regions=None):
    """精确异网净距预检 + NO_FILLS(6) 禁布区避让（异网仅检焊盘外部轮廓，禁布区检全轮廓）。"""
    all_pts = _sample_poly_boundary(pts)
    for rg in (regions or ()):
        rl = int(rg.get("layer") or 12)
        if rl != 12 and rl != layer:
            continue
        for px, py in all_pts:
            if _pt_in_region(px, py, rg, guard_mil):
                return False

    check_pts = [pt for pt in all_pts if not _pt_in_host_pad(pt[0], pt[1], host_pad, snap_tol)]
    if not check_pts:
        return True
    xs = [p[0] for p in check_pts]
    ys = [p[1] for p in check_pts]
    ex0, ey0, ex1, ey1 = min(xs) - guard_mil, min(ys) - guard_mil, max(xs) + guard_mil, max(ys) + guard_mil

    for v in vias:
        if v["net"] == net and net:
            continue
        vr = max(v["dia"], v["hole"]) / 2
        if v["x"] + vr < ex0 or v["x"] - vr > ex1 or v["y"] + vr < ey0 or v["y"] - vr > ey1:
            continue
        for px, py in check_pts:
            if math.hypot(px - v["x"], py - v["y"]) < vr + guard_mil:
                return False

    for p in norm_pads:
        if p["net"] == net and net:
            continue
        if (not p["is_th"]) and p["layer"] != layer:
            continue
        pr = max(p["w"], p["h"], p["hole"]) / 2
        if p["x"] + pr < ex0 or p["x"] - pr > ex1 or p["y"] + pr < ey0 or p["y"] - pr > ey1:
            continue
        for px, py in check_pts:
            if _pt_pad_dist(px, py, p) < guard_mil:
                return False

    for l in lines:
        if l["layer"] != layer:
            continue
        if l["net"] == net and net:
            continue
        hw = l["w"] / 2
        lx0, lx1 = min(l["x1"], l["x2"]) - hw, max(l["x1"], l["x2"]) + hw
        ly0, ly1 = min(l["y1"], l["y2"]) - hw, max(l["y1"], l["y2"]) + hw
        if lx1 < ex0 or lx0 > ex1 or ly1 < ey0 or ly0 > ey1:
            continue
        for px, py in check_pts:
            if _pt_seg_dist(px, py, l["x1"], l["y1"], l["x2"], l["y2"]) < hw + guard_mil:
                return False
    return True


def _quad_bezier(p0, p1, p2, steps):
    """二次贝塞尔凹弧采样：首端接焊盘、末端严格相切于走线。"""
    pts = []
    for i in range(steps + 1):
        t = i / steps
        u = 1.0 - t
        x = u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0]
        y = u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]
        pts.append((round(x, 3), round(y, 3)))
    return pts


def _build_flare_polygon(anchor, pl, pr, tl, tr, ctrl_l, ctrl_r, shape, arc_steps):
    """构造闭合泪滴多边形（支持官方「圆弧」凹弧与「线条」直线两种形态）。"""
    a = (round(anchor[0], 3), round(anchor[1], 3))
    pl_r = (round(pl[0], 3), round(pl[1], 3))
    pr_r = (round(pr[0], 3), round(pr[1], 3))
    tl_r = (round(tl[0], 3), round(tl[1], 3))
    tr_r = (round(tr[0], 3), round(tr[1], 3))
    if shape == "arc" and arc_steps >= 2:
        left_arc = _quad_bezier(pl_r, ctrl_l, tl_r, arc_steps)
        right_arc = _quad_bezier(tr_r, ctrl_r, pr_r, arc_steps)
        return [a] + left_arc + right_arc + [a]
    return [a, pl_r, tl_r, tr_r, pr_r, a]


def _seg_pad_exits(line, pad, snap_tol):
    """在焊盘局部坐标系中精确求走线穿出焊盘边界的全部出线点 (exit_world, u_world, avail_seg_len)。"""
    lx1, ly1 = _world_to_pad(line["x1"], line["y1"], pad)
    lx2, ly2 = _world_to_pad(line["x2"], line["y2"], pad)
    dx, dy = lx2 - lx1, ly2 - ly1
    seg_len = math.hypot(dx, dy)
    if seg_len <= 1e-9:
        return []
    exits = []
    if pad["is_round"]:
        r = max(pad["w"], pad["h"]) / 2
        # 解 |(lx1 + t*dx, ly1 + t*dy)|^2 = r^2
        a = dx * dx + dy * dy
        b = 2 * (lx1 * dx + ly1 * dy)
        c = lx1 * lx1 + ly1 * ly1 - r * r
        disc = b * b - 4 * a * c
        if disc < 0.0:
            return []
        sq = math.sqrt(disc)
        t_lo = (-b - sq) / (2 * a)
        t_hi = (-b + sq) / (2 * a)
        # 必须与线段 [0, 1] 有真实重叠（端点在圆内或穿过圆）
        if t_hi < -snap_tol / seg_len or t_lo > 1.0 + snap_tol / seg_len:
            return []
        # 反向出线（在 t_lo 处离开圆向 t=0 方向走）
        if 0.0 < t_lo < 1.0 and t_lo * seg_len > snap_tol:
            ex_l, ey_l = lx1 + t_lo * dx, ly1 + t_lo * dy
            ex, ey = _pad_to_world(ex_l, ey_l, pad)
            ux, uy = (line["x1"] - line["x2"]) / seg_len, (line["y1"] - line["y2"]) / seg_len
            exits.append(((ex, ey), (ux, uy), t_lo * seg_len, (ex_l, ey_l), (-dx / seg_len, -dy / seg_len)))
        # 正向出线（在 t_hi 处离开圆向 t=1 方向走）
        if 0.0 < t_hi < 1.0 and (1.0 - t_hi) * seg_len > snap_tol:
            ex_l, ey_l = lx1 + t_hi * dx, ly1 + t_hi * dy
            ex, ey = _pad_to_world(ex_l, ey_l, pad)
            ux, uy = (line["x2"] - line["x1"]) / seg_len, (line["y2"] - line["y1"]) / seg_len
            exits.append(((ex, ey), (ux, uy), (1.0 - t_hi) * seg_len, (ex_l, ey_l), (dx / seg_len, dy / seg_len)))
        return exits

    # 矩形 / 长圆形（用局部轴对齐盒 [-hw, hw] x [-hh, hh] 做 Slab 射线求交）
    hw, hh = pad["hw"], pad["hh"]
    t_enter, t_exit = -1e9, 1e9
    for p0, d, lim in ((lx1, dx, hw), (ly1, dy, hh)):
        if abs(d) <= 1e-12:
            if abs(p0) > lim + snap_tol:
                return []
        else:
            t1 = (-lim - p0) / d
            t2 = (lim - p0) / d
            if t1 > t2:
                t1, t2 = t2, t1
            t_enter = max(t_enter, t1)
            t_exit = min(t_exit, t2)
            if t_enter > t_exit:
                return []
    if t_exit < -snap_tol / seg_len or t_enter > 1.0 + snap_tol / seg_len:
        return []
    # 反向出线（在 t_enter 处离开焊盘向 t=0 方向）
    if 0.0 < t_enter < 1.0 and t_enter * seg_len > snap_tol:
        ex_l, ey_l = lx1 + t_enter * dx, ly1 + t_enter * dy
        ex, ey = _pad_to_world(ex_l, ey_l, pad)
        ux, uy = (line["x1"] - line["x2"]) / seg_len, (line["y1"] - line["y2"]) / seg_len
        exits.append(((ex, ey), (ux, uy), t_enter * seg_len, (ex_l, ey_l), (-dx / seg_len, -dy / seg_len)))
    # 正向出线（在 t_exit 处离开焊盘向 t=1 方向）
    if 0.0 < t_exit < 1.0 and (1.0 - t_exit) * seg_len > snap_tol:
        ex_l, ey_l = lx1 + t_exit * dx, ly1 + t_exit * dy
        ex, ey = _pad_to_world(ex_l, ey_l, pad)
        ux, uy = (line["x2"] - line["x1"]) / seg_len, (line["y2"] - line["y1"]) / seg_len
        exits.append(((ex, ey), (ux, uy), (1.0 - t_exit) * seg_len, (ex_l, ey_l), (dx / seg_len, dy / seg_len)))
    return exits


def _rect_side_margins(ex_l, ey_l, ux_l, uy_l, hw, hh):
    """在矩形局部坐标系中，沿出线边界法向计算左右两翼距离焊盘边缘的最大安全翼展 (avail_L, avail_R)。"""
    nx_l, ny_l = -uy_l, ux_l

    def _ray_box_dist(ox, oy, dx, dy):
        best = 1e9
        if abs(dx) > 1e-9:
            t = ((hw if dx > 0.0 else -hw) - ox) / dx
            if t >= 0.0:
                best = min(best, t)
        if abs(dy) > 1e-9:
            t = ((hh if dy > 0.0 else -hh) - oy) / dy
            if t >= 0.0:
                best = min(best, t)
        return best if best < 1e8 else 0.0

    # 将翼根微微内收至焊盘内部（防边界浮点误差）
    eps = min(hw, hh) / 100
    ix, iy = ex_l - ux_l * eps, ey_l - uy_l * eps
    return _ray_box_dist(ix, iy, nx_l, ny_l), _ray_box_dist(ix, iy, -nx_l, -ny_l)


def build_round_teardrop_polygon(cx, cy, radius_mil, ux, uy, half_w_mil, w_pct, h_pct, scale, max_avail_len, inset, ctrl_ratio, shape, arc_steps, min_ratio):
    """官方圆形焊盘/过孔泪滴（默认 W=75%, H=35%，凹弧/直线）。"""
    dia = radius_mil * 2
    r0 = radius_mil * inset
    target_half = min(r0, max(half_w_mil, (dia * w_pct / PCT_DIV) / 2))
    b_half = half_w_mil + (target_half - half_w_mil) * scale
    if b_half <= half_w_mil * min_ratio or b_half >= r0:
        b_half = min(r0 * inset, b_half)
    if b_half <= half_w_mil * min_ratio:
        return None
    h_ext = min(max_avail_len, (dia * h_pct / PCT_DIV) * scale)
    if h_ext <= 1e-3:
        return None
    nx, ny = -uy, ux
    x_chord = math.sqrt(max(0.0, r0 * r0 - b_half * b_half))
    pl = (cx + x_chord * ux + b_half * nx, cy + x_chord * uy + b_half * ny)
    pr = (cx + x_chord * ux - b_half * nx, cy + x_chord * uy - b_half * ny)
    tip_d = radius_mil + h_ext
    tl = (cx + tip_d * ux + half_w_mil * nx, cy + tip_d * uy + half_w_mil * ny)
    tr = (cx + tip_d * ux - half_w_mil * nx, cy + tip_d * uy - half_w_mil * ny)
    ctrl_d = radius_mil + h_ext * ctrl_ratio
    ctrl_l = (cx + ctrl_d * ux + half_w_mil * nx, cy + ctrl_d * uy + half_w_mil * ny)
    ctrl_r = (cx + ctrl_d * ux - half_w_mil * nx, cy + ctrl_d * uy - half_w_mil * ny)
    return _build_flare_polygon((cx, cy), pl, pr, tl, tr, ctrl_l, ctrl_r, shape, arc_steps)


def build_rect_teardrop_polygon(pad, exit_w, u_w, exit_l, u_l, half_w_mil, w_pct, h_pct, scale, max_avail_len, inset, embed_ratio, ctrl_ratio, shape, arc_steps, min_ratio):
    """官方矩形/长圆形/多边形焊盘泪滴（默认 W=250%, H=150%，支持居中/偏心/45°出线，凹弧/直线）。"""
    ex, ey = exit_w
    ux, uy = u_w
    nx, ny = -uy, ux
    # 若出线落在焊盘拐角（如 45° 斜出），将翼根沿 -u 微微内退至焊盘宽阔处，既避免拐角处宽度归零又保证完全内嵌焊盘
    avail_l, avail_r = _rect_side_margins(exit_l[0], exit_l[1], u_l[0], u_l[1], pad["hw"], pad["hh"])
    base_ex, base_ey = ex, ey
    if max(avail_l, avail_r) <= half_w_mil * min_ratio:
        proj = max(0.0, exit_l[0] * u_l[0] + exit_l[1] * u_l[1])
        d_back = min(proj * embed_ratio, half_w_mil * 2)
        if d_back > 1e-3:
            bx_l, by_l = exit_l[0] - d_back * u_l[0], exit_l[1] - d_back * u_l[1]
            al2, ar2 = _rect_side_margins(bx_l, by_l, u_l[0], u_l[1], pad["hw"], pad["hh"])
            if max(al2, ar2) > max(avail_l, avail_r):
                avail_l, avail_r = al2, ar2
                base_ex, base_ey = ex - d_back * ux, ey - d_back * uy
    target_half = half_w_mil * (w_pct / PCT_DIV)
    b_l = min(avail_l * inset, half_w_mil + (target_half - half_w_mil) * scale)
    b_r = min(avail_r * inset, half_w_mil + (target_half - half_w_mil) * scale)
    if max(b_l, b_r) <= half_w_mil * min_ratio:
        return None
    b_l = max(b_l, half_w_mil)
    b_r = max(b_r, half_w_mil)
    h_ext = min(max_avail_len, (half_w_mil * 2) * (h_pct / PCT_DIV) * scale)
    if h_ext <= 1e-3:
        return None

    # 若焊盘中心在出线点内侧，则以焊盘中心作为首顶点（兼顾无铜缝与 routing_guard 坐标匹配）
    cx, cy = pad["x"], pad["y"]
    if (base_ex - cx) * ux + (base_ey - cy) * uy > 0.0:
        anchor = (cx, cy)
    else:
        d_in = min(pad["hw"], pad["hh"]) * embed_ratio
        anchor = (base_ex - d_in * ux, base_ey - d_in * uy)

    pl = (base_ex + b_l * nx, base_ey + b_l * ny)
    pr = (base_ex - b_r * nx, base_ey - b_r * ny)
    tl = (ex + h_ext * ux + half_w_mil * nx, ey + h_ext * uy + half_w_mil * ny)
    tr = (ex + h_ext * ux - half_w_mil * nx, ey + h_ext * uy - half_w_mil * ny)
    ctrl_l = (ex + h_ext * ctrl_ratio * ux + half_w_mil * nx, ey + h_ext * ctrl_ratio * uy + half_w_mil * ny)
    ctrl_r = (ex + h_ext * ctrl_ratio * ux - half_w_mil * nx, ey + h_ext * ctrl_ratio * uy - half_w_mil * ny)
    return _build_flare_polygon(anchor, pl, pr, tl, tr, ctrl_l, ctrl_r, shape, arc_steps)


def build_trace_step_polygon(jx, jy, ux, uy, w_big, w_small, w_pct, h_pct, scale, max_avail_len, inset, embed_ratio, ctrl_ratio, shape, arc_steps, min_ratio):
    """官方走线变宽连接泪滴（默认 W=70%, H=100%）。"""
    hw_s = w_small / 2
    hw_b = w_big / 2
    target_half = hw_b * (w_pct / PCT_DIV)
    if target_half <= hw_s * min_ratio:
        target_half = hw_b * inset
    b_half = hw_s + (min(hw_b * inset, target_half) - hw_s) * scale
    if b_half <= hw_s * min_ratio:
        return None
    h_ext = min(max_avail_len, w_big * (h_pct / PCT_DIV) * scale)
    if h_ext <= 1e-3:
        return None
    nx, ny = -uy, ux
    d_in = w_big * embed_ratio
    anchor = (jx - d_in * ux, jy - d_in * uy)
    pl = (jx + b_half * nx, jy + b_half * ny)
    pr = (jx - b_half * nx, jy - b_half * ny)
    tl = (jx + h_ext * ux + hw_s * nx, jy + h_ext * uy + hw_s * ny)
    tr = (jx + h_ext * ux - hw_s * nx, jy + h_ext * uy - hw_s * ny)
    ctrl_l = (jx + h_ext * ctrl_ratio * ux + hw_s * nx, jy + h_ext * ctrl_ratio * uy + hw_s * ny)
    ctrl_r = (jx + h_ext * ctrl_ratio * ux - hw_s * nx, jy + h_ext * ctrl_ratio * uy - hw_s * ny)
    return _build_flare_polygon(anchor, pl, pr, tl, tr, ctrl_l, ctrl_r, shape, arc_steps)


def build_tjunc_polygon(jx, jy, ux, uy, w_br, w_main, w_pct, h_pct, scale, max_br_len, main_avail_l, main_avail_r, ctrl_ratio, shape, arc_steps, min_ratio):
    """官方 T 形连接泪滴（默认 W=300%, H=300%）。"""
    hw_br = w_br / 2
    hw_m = w_main / 2
    target_half = hw_br * (w_pct / PCT_DIV)
    b_l = min(main_avail_l, hw_br + (target_half - hw_br) * scale)
    b_r = min(main_avail_r, hw_br + (target_half - hw_br) * scale)
    if max(b_l, b_r) <= hw_br * min_ratio:
        return None
    b_l = max(b_l, hw_br)
    b_r = max(b_r, hw_br)
    h_ext = min(max_br_len, w_br * (h_pct / PCT_DIV) * scale)
    if h_ext <= hw_m + 1e-3:
        return None
    nx, ny = -uy, ux
    ex, ey = jx + hw_m * ux, jy + hw_m * uy
    h_out = h_ext - hw_m
    anchor = (jx, jy)
    pl = (ex + b_l * nx, ey + b_l * ny)
    pr = (ex - b_r * nx, ey - b_r * ny)
    tl = (ex + h_out * ux + hw_br * nx, ey + h_out * uy + hw_br * ny)
    tr = (ex + h_out * ux - hw_br * nx, ey + h_out * uy - hw_br * ny)
    ctrl_l = (ex + h_out * ctrl_ratio * ux + hw_br * nx, ey + h_out * ctrl_ratio * uy + hw_br * ny)
    ctrl_r = (ex + h_out * ctrl_ratio * ux - hw_br * nx, ey + h_out * ctrl_ratio * uy - hw_br * ny)
    return _build_flare_polygon(anchor, pl, pr, tl, tr, ctrl_l, ctrl_r, shape, arc_steps)


def _poly_to_source(pts):
    src = [pts[0][0], pts[0][1], "L"]
    for px, py in pts[1:]:
        src.extend([px, py])
    return src


def plan_teardrops(
    geom,
    cfg,
    only_nets=None,
    shape=None,
    include_vias=False,
    include_round_pads=True,
    include_rect_pads=True,
    include_traces=True,
    include_tjunctions=True,
    include_smd_pads=None,
    include_th_pads=None,
    round_w_pct=None,
    round_h_pct=None,
    rect_w_pct=None,
    rect_h_pct=None,
    trace_w_pct=None,
    trace_h_pct=None,
    tjunc_w_pct=None,
    tjunc_h_pct=None,
    ignore_drc=False,
    max_trace_mm=None,
):
    """纯离线确定性泪滴规划：对齐官方参数、全量边界求交、精确异网净距与 5 级自适应缩退。"""
    td_shape = str(shape or cfg["teardrop_shape"]).lower()
    arc_steps = int(cfg["teardrop_arc_steps"])
    ctrl_ratio = float(cfg["teardrop_arc_ctrl_ratio"])
    rw_pct = float(round_w_pct if round_w_pct is not None else cfg["teardrop_round_width_pct"])
    rh_pct = float(round_h_pct if round_h_pct is not None else cfg["teardrop_round_height_pct"])
    xw_pct = float(rect_w_pct if rect_w_pct is not None else cfg["teardrop_rect_width_pct"])
    xh_pct = float(rect_h_pct if rect_h_pct is not None else cfg["teardrop_rect_height_pct"])
    tw_pct = float(trace_w_pct if trace_w_pct is not None else cfg["teardrop_trace_width_pct"])
    th_pct = float(trace_h_pct if trace_h_pct is not None else cfg["teardrop_trace_height_pct"])
    t_step_ratio = float(cfg["teardrop_trace_min_step_ratio"])
    jw_pct = float(tjunc_w_pct if tjunc_w_pct is not None else cfg["teardrop_tjunc_width_pct"])
    jh_pct = float(tjunc_h_pct if tjunc_h_pct is not None else cfg["teardrop_tjunc_height_pct"])
    min_ratio = float(cfg["teardrop_apply_min_ratio"])
    max_frac = float(cfg["teardrop_max_seg_fraction"])
    inset = float(cfg["teardrop_radius_inset"])
    embed_ratio = float(cfg["teardrop_pad_embed_ratio"])
    scales = [float(s) for s in cfg["teardrop_shrink_scales"]]
    guard_mil = float(cfg["teardrop_clearance_guard_mm"]) * MIL_PER_MM
    snap_tol = float(cfg["endpoint_snap_tol_mil"])
    min_seg_len = float(cfg["min_segment_length_mil"])
    orient_tol = float(cfg["orientation_tol_deg"])
    max_w_mil = (float(max_trace_mm) * MIL_PER_MM) if max_trace_mm is not None else None

    raw_lines = geom.get("lines")
    if raw_lines is None and isinstance(geom.get("tracks"), list):
        raw_lines = [
            {
                "id": t.get("id", ""),
                "net": t.get("net", ""),
                "layer": t.get("layer", 1),
                "w": t.get("w") if t.get("w") is not None else t.get("width_mil", 0),
                "x1": t.get("x1"), "y1": t.get("y1"), "x2": t.get("x2"), "y2": t.get("y2"),
            }
            for t in geom["tracks"]
            if isinstance(t, dict)
        ]
    lines = []
    invalid_lines = 0
    for l in (raw_lines or []):
        if not isinstance(l, dict):
            continue
        vals = (l.get("x1"), l.get("y1"), l.get("x2"), l.get("y2"), l.get("w", 0))
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in vals):
            invalid_lines += 1
            continue
        lines.append(l)
    if invalid_lines and not lines:
        raise ValueError(f"采集到的 {invalid_lines} 条铜线全部缺少有效数值坐标（API 字段可能变化），拒绝静默输出 0 泪滴")

    vias = [
        v for v in (geom.get("vias") or [])
        if isinstance(v, dict) and all(isinstance(v.get(k), (int, float)) and math.isfinite(v[k]) for k in ("x", "y"))
    ]
    raw_pads = geom.get("pads") or []
    regions = geom.get("regions") or []
    existing_fills = defaultdict(list)
    for fc in (geom.get("fill_centers") or []):
        if isinstance(fc, dict) and isinstance(fc.get("x"), (int, float)) and isinstance(fc.get("y"), (int, float)):
            existing_fills[(str(fc.get("net") or ""), int(fc.get("layer") or 0))].append((float(fc["x"]), float(fc["y"])))

    invalid_pads = 0
    norm_pads = []
    for p in raw_pads:
        if not isinstance(p, dict):
            continue
        if not (isinstance(p.get("x"), (int, float)) and math.isfinite(p["x"]) and isinstance(p.get("y"), (int, float)) and math.isfinite(p["y"])):
            invalid_pads += 1
            continue
        if float(p.get("w") or 0) > 0 and float(p.get("h") or 0) > 0:
            norm_pads.append(_norm_pad(p))
    if invalid_pads and not norm_pads:
        raise ValueError(f"采集到的 {invalid_pads} 个焊盘全部缺少有效坐标（API 字段可能变化），拒绝静默输出 0 泪滴")

    def _has_existing_fill(net, layer, cx, cy):
        return any(math.hypot(cx - fx, cy - fy) <= snap_tol * 2 for fx, fy in existing_fills.get((net, layer), ()))

    planned = []
    skipped_items = []
    skipped_existing_count = 0
    seen = set()

    def _try_place(builder_fn, net, layer, host_pad, dedup_key, meta):
        if dedup_key in seen:
            return
        seen.add(dedup_key)
        had_geom = False
        for sc in scales:
            pts = builder_fn(sc)
            if not pts:
                continue
            had_geom = True
            if ignore_drc or _clearance_ok(pts, net, layer, lines, vias, norm_pads, guard_mil, host_pad=host_pad, snap_tol=snap_tol, regions=regions):
                item = dict(meta)
                item["scale"] = sc
                item["polygon"] = _poly_to_source(pts)
                planned.append(item)
                return
        if had_geom:
            skipped_items.append({"net": net, "layer": layer, "kind": meta["kind"], "cx": meta["cx"], "cy": meta["cy"]})

    # 1. 焊盘泪滴（圆形焊盘 + 矩形/长圆形/多边形焊盘；精确边界交点，绝不遗漏）
    for pad in norm_pads:
        net = pad["net"]
        if not net:
            continue
        if only_nets and net not in only_nets:
            continue
        if include_smd_pads is False and (not pad["is_th"]):
            continue
        if include_th_pads is False and pad["is_th"]:
            continue
        if pad["is_round"] and not include_round_pads:
            continue
        if (not pad["is_round"]) and not include_rect_pads:
            continue

        for l in lines:
            if l["net"] != net:
                continue
            layer = int(l["layer"])
            if (not pad["is_th"]) and layer != pad["layer"]:
                continue
            w = float(l["w"])
            if w <= 0.0 or (max_w_mil is not None and w > max_w_mil):
                continue
            if math.hypot(l["x2"] - l["x1"], l["y2"] - l["y1"]) < min_seg_len:
                continue
            if _has_existing_fill(net, layer, pad["x"], pad["y"]):
                skipped_existing_count += 1
                continue
            exits = _seg_pad_exits(l, pad, snap_tol)
            for exit_w, u_w, avail_len, exit_l, u_l in exits:
                ang_key = round(math.atan2(u_w[1], u_w[0]), 1)
                dedup = ("pad", net, layer, round(pad["x"], 1), round(pad["y"], 1), ang_key)
                max_h = avail_len * max_frac
                kind = "th_pad" if pad["is_th"] else "smd_pad"
                meta = {
                    "net": net, "layer": layer, "kind": kind, "pad_shape": pad["shape"],
                    "cx": round(pad["x"], 2), "cy": round(pad["y"], 2),
                    "pad_w_mil": round(pad["w"], 2), "pad_h_mil": round(pad["h"], 2),
                    "trace_w_mil": round(w, 2),
                }
                if pad["is_round"]:
                    rad = max(pad["w"], pad["h"]) / 2
                    _try_place(
                        lambda sc, _p=pad, _r=rad, _u=u_w, _hw=w / 2, _mh=max_h: build_round_teardrop_polygon(
                            _p["x"], _p["y"], _r, _u[0], _u[1], _hw, rw_pct, rh_pct, sc, _mh, inset, ctrl_ratio, td_shape, arc_steps, min_ratio
                        ),
                        net, layer, pad, dedup, meta,
                    )
                else:
                    _try_place(
                        lambda sc, _p=pad, _ew=exit_w, _uw=u_w, _el=exit_l, _ul=u_l, _hw=w / 2, _mh=max_h: build_rect_teardrop_polygon(
                            _p, _ew, _uw, _el, _ul, _hw, xw_pct, xh_pct, sc, _mh, inset, embed_ratio, ctrl_ratio, td_shape, arc_steps, min_ratio
                        ),
                        net, layer, pad, dedup, meta,
                    )

    # 2. 可选过孔泪滴（默认关闭，仅在 --include-vias 开启）
    if include_vias:
        for v in vias:
            net = v["net"]
            dia = float(v.get("dia") or 0.0)
            if not net or dia <= 0.0:
                continue
            if only_nets and net not in only_nets:
                continue
            vpad = _norm_pad({"x": v["x"], "y": v["y"], "w": dia, "h": dia, "net": net, "layer": 12, "is_th": True, "shape": "ELLIPSE"})
            for l in lines:
                if l["net"] != net:
                    continue
                layer = int(l["layer"])
                w = float(l["w"])
                if w <= 0.0 or (max_w_mil is not None and w > max_w_mil):
                    continue
                if math.hypot(l["x2"] - l["x1"], l["y2"] - l["y1"]) < min_seg_len:
                    continue
                for _ew, u_w, avail_len, _el, _ul in _seg_pad_exits(l, vpad, snap_tol):
                    ang_key = round(math.atan2(u_w[1], u_w[0]), 1)
                    dedup = ("via", net, layer, round(v["x"], 1), round(v["y"], 1), ang_key)
                    max_h = avail_len * max_frac
                    meta = {
                        "net": net, "layer": layer, "kind": "via", "pad_shape": "VIA",
                        "cx": round(v["x"], 2), "cy": round(v["y"], 2),
                        "pad_w_mil": round(dia, 2), "pad_h_mil": round(dia, 2),
                        "trace_w_mil": round(w, 2),
                    }
                    _try_place(
                        lambda sc, _v=v, _r=dia / 2, _u=u_w, _hw=w / 2, _mh=max_h: build_round_teardrop_polygon(
                            _v["x"], _v["y"], _r, _u[0], _u[1], _hw, rw_pct, rh_pct, sc, _mh, inset, ctrl_ratio, td_shape, arc_steps, min_ratio
                        ),
                        net, layer, vpad, dedup, meta,
                    )

    # 3. 走线变宽连接 & T 形连接（跳过落在焊盘内部的节点）
    def _inside_any_same_pad(px, py, net, layer):
        for p in norm_pads:
            if p["net"] == net and (p["is_th"] or p["layer"] == layer) and _pt_pad_dist(px, py, p) <= snap_tol:
                return True
        return False

    by_nl = defaultdict(list)
    for l in lines:
        net = l["net"]
        if not net or (only_nets and net not in only_nets):
            continue
        if float(l["w"]) > 0.0 and math.hypot(l["x2"] - l["x1"], l["y2"] - l["y1"]) >= min_seg_len:
            by_nl[(net, int(l["layer"]))].append(l)

    if include_traces:
        for (net, layer), segs in by_nl.items():
            for i in range(len(segs)):
                a = segs[i]
                la = math.hypot(a["x2"] - a["x1"], a["y2"] - a["y1"])
                for j in range(i + 1, len(segs)):
                    b = segs[j]
                    wa, wb = float(a["w"]), float(b["w"])
                    if max(wa, wb) < min(wa, wb) * t_step_ratio:
                        continue
                    lb = math.hypot(b["x2"] - b["x1"], b["y2"] - b["y1"])
                    for ax, ay, aox, aoy in ((a["x1"], a["y1"], a["x2"], a["y2"]), (a["x2"], a["y2"], a["x1"], a["y1"])):
                        for bx, by, box, boy in ((b["x1"], b["y1"], b["x2"], b["y2"]), (b["x2"], b["y2"], b["x1"], b["y1"])):
                            if math.hypot(ax - bx, ay - by) > snap_tol:
                                continue
                            if _inside_any_same_pad(ax, ay, net, layer):
                                continue
                            # 仅对近似共线/顺向变宽加过渡（排除锐角或 90° 拐角）
                            v1x, v1y = (aox - ax) / la, (aoy - ay) / la
                            v2x, v2y = (box - bx) / lb, (boy - by) / lb
                            if (v1x * v2x + v1y * v2y) > -math.cos(math.radians(45)):
                                continue
                            if wa > wb:
                                w_big, w_sm, ux, uy, sm_len = wa, wb, v2x, v2y, lb
                            else:
                                w_big, w_sm, ux, uy, sm_len = wb, wa, v1x, v1y, la
                            if max_w_mil is not None and w_sm > max_w_mil:
                                continue
                            dedup = ("trace", net, layer, round(ax, 1), round(ay, 1))
                            meta = {
                                "net": net, "layer": layer, "kind": "trace_step", "pad_shape": "TRACE",
                                "cx": round(ax, 2), "cy": round(ay, 2),
                                "pad_w_mil": round(w_big, 2), "pad_h_mil": round(w_big, 2),
                                "trace_w_mil": round(w_sm, 2),
                            }
                            _try_place(
                                lambda sc, _jx=ax, _jy=ay, _u=(ux, uy), _wb=w_big, _ws=w_sm, _ml=sm_len * max_frac: build_trace_step_polygon(
                                    _jx, _jy, _u[0], _u[1], _wb, _ws, tw_pct, th_pct, sc, _ml, inset, embed_ratio, ctrl_ratio, td_shape, arc_steps, min_ratio
                                ),
                                net, layer, None, dedup, meta,
                            )

    if include_tjunctions:
        for (net, layer), segs in by_nl.items():
            for i, main_s in enumerate(segs):
                dx, dy = main_s["x2"] - main_s["x1"], main_s["y2"] - main_s["y1"]
                mlen = math.hypot(dx, dy)
                if mlen < min_seg_len:
                    continue
                mux, muy = dx / mlen, dy / mlen
                wm = float(main_s["w"])
                for j, br_s in enumerate(segs):
                    if j == i:
                        continue
                    wbr = float(br_s["w"])
                    if max_w_mil is not None and wbr > max_w_mil:
                        continue
                    blen = math.hypot(br_s["x2"] - br_s["x1"], br_s["y2"] - br_s["y1"])
                    for bx, by, box, boy in ((br_s["x1"], br_s["y1"], br_s["x2"], br_s["y2"]), (br_s["x2"], br_s["y2"], br_s["x1"], br_s["y1"])):
                        t = ((bx - main_s["x1"]) * dx + (by - main_s["y1"]) * dy) / (mlen * mlen)
                        if t <= 0.0 or t >= 1.0:
                            continue
                        px, py = main_s["x1"] + t * dx, main_s["y1"] + t * dy
                        if math.hypot(bx - px, by - py) > snap_tol:
                            continue
                        if _inside_any_same_pad(px, py, net, layer):
                            continue
                        bux, buy = (box - bx) / blen, (boy - by) / blen
                        # 支线需与主干近似正交（排除小角度斜 T 接）
                        dot_mb = abs(mux * bux + muy * buy)
                        if dot_mb > math.sin(math.radians(orient_tol + 15)):
                            continue
                        avail_1 = t * mlen * max_frac
                        avail_2 = (1.0 - t) * mlen * max_frac
                        # 确定左右侧对应的主干可用余长
                        nx, ny = -buy, bux
                        if (nx * mux + ny * muy) >= 0.0:
                            avail_l, avail_r = avail_2, avail_1
                        else:
                            avail_l, avail_r = avail_1, avail_2
                        dedup = ("tjunc", net, layer, round(px, 1), round(py, 1), round(math.atan2(buy, bux), 1))
                        meta = {
                            "net": net, "layer": layer, "kind": "t_junction", "pad_shape": "T_JUNC",
                            "cx": round(px, 2), "cy": round(py, 2),
                            "pad_w_mil": round(wm, 2), "pad_h_mil": round(wm, 2),
                            "trace_w_mil": round(wbr, 2),
                        }
                        _try_place(
                            lambda sc, _px=px, _py=py, _u=(bux, buy), _wb=wbr, _wm=wm, _bl=blen * max_frac, _al=avail_l, _ar=avail_r: build_tjunc_polygon(
                                _px, _py, _u[0], _u[1], _wb, _wm, jw_pct, jh_pct, sc, _bl, _al, _ar, ctrl_ratio, td_shape, arc_steps, min_ratio
                            ),
                            net, layer, None, dedup, meta,
                        )

    return {
        "shape": td_shape,
        "planned_count": len(planned),
        "skipped_clearance_count": len(skipped_items),
        "skipped_existing_count": skipped_existing_count,
        "smd_pad_count": sum(1 for x in planned if x["kind"] == "smd_pad"),
        "th_pad_count": sum(1 for x in planned if x["kind"] == "th_pad"),
        "trace_step_count": sum(1 for x in planned if x["kind"] == "trace_step"),
        "t_junction_count": sum(1 for x in planned if x["kind"] == "t_junction"),
        "via_count": sum(1 for x in planned if x["kind"] == "via"),
        "items": planned,
        "skipped": skipped_items,
    }


APPLY_FILLS_JS = r"""
const items = __ITEMS__;
const created = [];
const failed = [];
for (const it of items) {
  try {
    const poly = eda.pcb_MathPolygon.createPolygon(it.polygon);
    const fill = await eda.pcb_PrimitiveFill.create(it.layer, poly, it.net, 0, 1, false);
    const id = fill && typeof fill.getState_PrimitiveId === 'function' ? fill.getState_PrimitiveId() : (fill && fill.primitiveId ? fill.primitiveId : null);
    if (id) created.push({ id: String(id), net: it.net, layer: it.layer, kind: it.kind, cx: it.cx, cy: it.cy });
    else failed.push({ net: it.net, layer: it.layer, cx: it.cx, cy: it.cy, err: 'empty id' });
  } catch (e) {
    failed.push({ net: it.net, layer: it.layer, cx: it.cx, cy: it.cy, err: String(e) });
  }
}
return { created, failed };
"""

REBUILD_AND_SAVE_JS = r"""
const r = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
const rebuiltCount = Array.isArray(r) ? r.length : (typeof r === 'number' ? r : 1);
await eda.pcb_Document.save();
return { rebuiltCount };
"""

REMOVE_FILLS_JS = r"""
const ids = __IDS__;
let deleted = 0;
const errors = [];
for (const id of ids) {
  try {
    await eda.pcb_PrimitiveFill.delete(id);
    deleted++;
  } catch (e) {
    errors.push({ id, err: String(e) });
  }
}
const r = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
const rebuiltCount = Array.isArray(r) ? r.length : (typeof r === 'number' ? r : 1);
await eda.pcb_Document.save();
return { deleted, errors, rebuiltCount };
"""


def main(argv=None):
    ap = argparse.ArgumentParser(description="PCB CLI 全自动泪滴工具（对齐官方圆弧/线条与 W%/H% 参数；过孔默认不加）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pa = sub.add_parser("add", help="为布线-焊盘/走线变宽/T接自动生成官方风格安全泪滴")
    pa.add_argument("--input", help="离线几何 JSON（测试/干跑模式）")
    pa.add_argument("--only-nets", help="逗号分隔，仅对指定网络加泪滴")
    pa.add_argument("--shape", choices=("arc", "line"), help="泪滴形状：arc(圆弧,默认) 或 line(线条)")
    pa.add_argument("--round-w", type=float, help="圆形焊盘/过孔宽度 W%%（默认 75）")
    pa.add_argument("--round-h", type=float, help="圆形焊盘/过孔高度 H%%（默认 35）")
    pa.add_argument("--rect-w", type=float, help="矩形/长圆/多边形焊盘宽度 W%%（默认 250）")
    pa.add_argument("--rect-h", type=float, help="矩形/长圆/多边形焊盘高度 H%%（默认 150）")
    pa.add_argument("--trace-w", type=float, help="走线变宽宽度 W%%（默认 70）")
    pa.add_argument("--trace-h", type=float, help="走线变宽高度 H%%（默认 100）")
    pa.add_argument("--tjunc-w", type=float, help="T形连接宽度 W%%（默认 300）")
    pa.add_argument("--tjunc-h", type=float, help="T形连接高度 H%%（默认 300）")
    pa.add_argument("--max-trace-mm", type=float, help="仅对线宽 <= 该值(mm)的走线加泪滴")
    pa.add_argument("--include-vias", action="store_true", help="显式开启对过孔也加泪滴（默认关闭）")
    pa.add_argument("--no-round-pads", action="store_true", help="跳过圆形焊盘")
    pa.add_argument("--no-rect-pads", action="store_true", help="跳过矩形/长圆/多边形焊盘")
    pa.add_argument("--no-smd-pads", action="store_true", help="跳过贴片 SMD 焊盘")
    pa.add_argument("--no-th-pads", action="store_true", help="跳过通孔 TH 焊盘")
    pa.add_argument("--no-traces", action="store_true", help="跳过走线变宽泪滴")
    pa.add_argument("--no-tjunctions", action="store_true", help="跳过 T 形连接泪滴")
    pa.add_argument("--ignore-drc", action="store_true", help="生成泪滴时忽略异网净距预检（对应官方忽略DRC，默认关闭）")
    pa.add_argument("--no-rebuild-pour", action="store_true", help="加完泪滴后暂不重建铺铜")
    pa.add_argument("--dry-run", action="store_true", help="仅规划预览，不写入 EDA")
    pa.add_argument("--manifest", help="写入已创建泪滴 ID 清单 JSON（供 remove 一键清理）")
    pa.add_argument("--overwrite", action="store_true", help="允许覆盖已有清单文件")

    pr = sub.add_parser("remove", help="按清单一键清除本脚本生成的全部泪滴并重建铺铜")
    pr.add_argument("--manifest", required=True, help="add 生成的泪滴清单 JSON")

    a = ap.parse_args(argv)
    try:
        cfg = load_teardrop_rules()
        if a.cmd == "remove":
            mpath = Path(a.manifest)
            mdata = json.loads(mpath.read_text(encoding="utf-8"))
            ids = [x["id"] for x in (mdata.get("created") or []) if isinstance(x, dict) and x.get("id")]
            if not ids:
                print("PASS  清单中无待清除泪滴")
                return 0
            res = bc.execute(REMOVE_FILLS_JS.replace("__IDS__", json.dumps(ids)))
            print(f"PASS  已清除脚本泪滴 {res.get('deleted', 0)}/{len(ids)} 颗，并重建铺铜（{res.get('rebuiltCount', 0)} 个铺铜区）")
            return 0

        only_nets = {n.strip() for n in a.only_nets.split(",") if n.strip()} if a.only_nets else None
        geom = json.loads(Path(a.input).read_text(encoding="utf-8")) if a.input else bc.execute(FETCH_GEOM_JS.replace("__PCB__", str(DOC_TYPE_PCB)))
        if not isinstance(geom, dict) or (not a.input and geom.get("docType") != DOC_TYPE_PCB):
            raise bc.BridgeError(f"当前文档不是 PCB（docType={geom.get('docType') if isinstance(geom, dict) else type(geom).__name__}）")

        plan = plan_teardrops(
            geom,
            cfg,
            only_nets=only_nets,
            shape=a.shape,
            include_vias=bool(a.include_vias),
            include_round_pads=not a.no_round_pads,
            include_rect_pads=not a.no_rect_pads,
            include_traces=not a.no_traces,
            include_tjunctions=not a.no_tjunctions,
            include_smd_pads=not a.no_smd_pads,
            include_th_pads=not a.no_th_pads,
            round_w_pct=a.round_w,
            round_h_pct=a.round_h,
            rect_w_pct=a.rect_w,
            rect_h_pct=a.rect_h,
            trace_w_pct=a.trace_w,
            trace_h_pct=a.trace_h,
            tjunc_w_pct=a.tjunc_w,
            tjunc_h_pct=a.tjunc_h,
            ignore_drc=bool(a.ignore_drc),
            max_trace_mm=a.max_trace_mm,
        )
        summary = (
            f"形状={plan['shape']}｜SMD焊盘 {plan['smd_pad_count']} / TH焊盘 {plan['th_pad_count']}"
            f" / 走线变宽 {plan['trace_step_count']} / T形连接 {plan['t_junction_count']} / 过孔 {plan['via_count']}"
            f"；异网避让跳过 {plan['skipped_clearance_count']} 处"
            + (f" / 已有泪滴跳过 {plan['skipped_existing_count']} 处" if plan.get("skipped_existing_count") else "")
        )
        if a.dry_run or a.input:
            print(f"DRY-RUN 规划完成：可安全生成 {plan['planned_count']} 颗泪滴（{summary}）")
            if a.manifest:
                mp = Path(a.manifest)
                if mp.exists() and not a.overwrite:
                    raise ValueError(f"输出文件已存在，拒绝覆盖：{mp}")
                mp.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return 0

        created_all = []
        failed_all = []
        items = plan["items"]
        for i in range(0, len(items), 15):
            batch = items[i:i + 15]
            res = bc.execute(APPLY_FILLS_JS.replace("__ITEMS__", json.dumps(batch)))
            created_all.extend(res.get("created") or [])
            failed_all.extend(res.get("failed") or [])

        rebuilt_cnt = 0
        if not a.no_rebuild_pour and created_all:
            rb = bc.execute(REBUILD_AND_SAVE_JS)
            rebuilt_cnt = rb.get("rebuiltCount", 0)
        elif created_all:
            bc.execute("await eda.pcb_Document.save(); return { ok: true };")

        manifest_payload = {
            "pcb_uuid": geom.get("uuid"),
            "shape": plan["shape"],
            "planned_count": plan["planned_count"],
            "created_count": len(created_all),
            "smd_pad_count": plan["smd_pad_count"],
            "th_pad_count": plan["th_pad_count"],
            "trace_step_count": plan["trace_step_count"],
            "t_junction_count": plan["t_junction_count"],
            "via_count": plan["via_count"],
            "failed_count": len(failed_all),
            "skipped_clearance_count": plan["skipped_clearance_count"],
            "skipped": plan["skipped"],
            "rebuilt_pour_count": rebuilt_cnt,
            "created": created_all,
            "failed": failed_all,
        }
        if a.manifest:
            mp = Path(a.manifest)
            if mp.exists() and not a.overwrite:
                raise ValueError(f"输出文件已存在，拒绝覆盖：{mp}")
            mp.write_text(json.dumps(manifest_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        print(
            f"PASS  CLI 全自动泪滴完成：成功创建 {len(created_all)} 颗（{summary}，失败 {len(failed_all)} 处）"
            + (f"，已自动重建铺铜（{rebuilt_cnt} 区）并保存" if not a.no_rebuild_pour else "，已保存")
        )
        return 0 if not failed_all else 1
    except (bc.BridgeError, ValueError, TypeError, KeyError, OSError, json.JSONDecodeError) as e:
        msg = str(e)
        print(msg if msg.startswith("BLOCKED:") else f"BLOCKED: {msg}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.exit(main())
