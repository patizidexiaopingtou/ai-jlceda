#!/usr/bin/env python3
"""原理图确定性排版、真实引脚自动连线、预期网表对账与整簇移位引擎（纯标准库，离线 + 内置 CLI）。

专为消除大模型画原理图时的"盲猜引脚坐标断线、摆放重叠乱序、挪件扯断线、假连接"问题设计。
所有几何阈值从 data/design-rules.json 读取；写操作默认干跑（仅输出可复核计划 JSON），
显式传入 --apply 才经内置 CLI 落图（遵守 SC-01/SC-07/SC-08/SC-09/SC-12）。

子命令：
  read-pins          经内置 CLI 一次回读当前原理图页真实 BBox 与全部引脚端点坐标及朝外方向
  plan-layout        按声明式模块布局意图，基于真实 BBox 确定性算出零重叠坐标与分色模块框
  route-connections  按真实引脚 ID 声明拓扑，自动沿引脚外延并跑正交避障寻路/转标签/挂电源地旗
  verify-netlist     Golden Netlist 门禁：比对预期网表与实际网表，精准检出断线、漏连分裂、串网与多余支路
  move-cluster       整簇同步平移器件、内部导线与电源地旗，防止单挪器件扯断线

退出码：0 成功/零差异；1 检出硬违例（断线/串网/重叠/无法连通）；2 输入非法或 CLI 异常（BLOCKED）。
"""
import argparse
import heapq
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RULES_PATH = ROOT / "data" / "design-rules.json"
sys.path.insert(0, str(HERE))
import cli_client as bc  # noqa: E402

DOC_TYPE_SCH = 1
DEFAULT_GRID = 10
AUTO_NET_RE = re.compile(r"^(?:\$1N\d+|NET\d+|AUTO_.*)$", re.IGNORECASE)
PIN_TOKEN_RE = re.compile(r"^([A-Za-z0-9_?+-]+)\.([^\s(]+)(?:\(.*\))?$")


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
    def unique(pairs):
        obj = {}
        for key, val in pairs:
            if key in obj:
                raise ValueError(f"JSON 键重复：{key}")
            obj[key] = val
        return obj
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def _write_json(path, obj, overwrite=False):
    p = Path(path)
    if p.exists() and not overwrite:
        raise ValueError(f"输出文件已存在，拒绝覆盖：{p}（如需覆盖请传 --overwrite）")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def snap_grid(val, grid=DEFAULT_GRID):
    if grid <= 0:
        return round(float(val), 3)
    return round(round(float(val) / grid) * grid, 3)


def infer_pin_direction(px, py, bbox, rotation=None):
    """根据引脚端点相对器件本体 BBox 的位置（优先）或旋转角推断朝外方向。"""
    if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
        x0, y0, x1, y1 = [float(v) for v in bbox]
        cx = (x0 + x1) / 2
        cy = (y0 + y1) / 2
        w = max(abs(x1 - x0), 1.0)
        h = max(abs(y1 - y0), 1.0)
        # 比较引脚到四条边的距离，最近边即为引脚伸出侧
        d_left = abs(px - x0)
        d_right = abs(px - x1)
        d_bottom = abs(py - y0)
        d_top = abs(py - y1)
        # 若引脚明显越出某一侧，直接判该侧
        best_dist = min(d_left, d_right, d_bottom, d_top)
        tol = 1e-3
        # 优先使用归一化方向打破对称平局
        nx = (px - cx) / (w / 2)
        ny = (py - cy) / (h / 2)
        half = 1 / 2
        if abs(d_left - best_dist) <= tol and nx <= -half:
            return "left"
        if abs(d_right - best_dist) <= tol and nx >= half:
            return "right"
        if abs(d_top - best_dist) <= tol and ny >= half:
            return "up"
        if abs(d_bottom - best_dist) <= tol and ny <= -half:
            return "down"
        if abs(nx) >= abs(ny):
            return "right" if nx >= 0 else "left"
        return "up" if ny >= 0 else "down"
    if isinstance(rotation, (int, float)):
        ang = int(round(float(rotation))) % 360
        return {0: "right", 90: "up", 180: "left", 270: "down"}.get(ang, "right")
    return "right"


DIR_VEC = {
    "right": (1.0, 0.0),
    "left": (-1.0, 0.0),
    "up": (0.0, 1.0),
    "down": (0.0, -1.0),
}


# ───────────────────────── 1. 在线回读真实引脚与 BBox ─────────────────────────

READ_PINS_JS = r"""
const d = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (!d || d.documentType !== __SCH__) { return { docType: d ? d.documentType : null }; }
const rd = (obj, fn, prop, defv) => {
  if (obj && typeof obj[fn] === 'function') {
    const v = obj[fn]();
    if (v !== undefined && v !== null) return v;
  }
  return (obj && obj[prop] !== undefined && obj[prop] !== null) ? obj[prop] : defv;
};
const num = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : null);

const all = (await eda.sch_PrimitiveComponent.getAll()) || [];
let sheet_bbox = null;
const components = [];
const netflags = [];

for (const c of all) {
  const ctype = String(rd(c, 'getState_ComponentType', 'componentType', '') || '');
  const pid = rd(c, 'getState_PrimitiveId', 'primitiveId', null);
  if (ctype === 'sheet') {
    try {
      const b = await eda.sch_Primitive.getPrimitivesBBox([pid]);
      if (b && typeof b.minX === 'number') sheet_bbox = [b.minX, b.minY, b.maxX, b.maxY];
    } catch (e) {}
    continue;
  }
  if (ctype === 'netflag') {
    netflags.push({
      id: String(pid || ''),
      name: String(rd(c, 'getState_Name', 'name', '') || ''),
      net: String(rd(c, 'getState_Net', 'net', '') || ''),
      x: num(rd(c, 'getState_X', 'x', null)),
      y: num(rd(c, 'getState_Y', 'y', null)),
      rotation: num(rd(c, 'getState_Rotation', 'rotation', 0)) || 0,
    });
    continue;
  }
  if (ctype !== 'part') continue;
  let bbox = null;
  try {
    const b = await eda.sch_Primitive.getPrimitivesBBox([pid]);
    if (b && typeof b.minX === 'number') bbox = [b.minX, b.minY, b.maxX, b.maxY];
  } catch (e) {}
  const ref = String(rd(c, 'getState_Designator', 'designator', '') || '').trim();
  const rawPins = (await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(pid)) || [];
  const pins = [];
  for (const p of rawPins) {
    const px = num(rd(p, 'getState_X', 'x', null));
    const py = num(rd(p, 'getState_Y', 'y', null));
    if (px === null || py === null) continue;
    pins.push({
      id: String(rd(p, 'getState_PrimitiveId', 'primitiveId', '') || ''),
      number: String(rd(p, 'getState_PinNumber', 'pinNumber', '') || '').trim(),
      name: String(rd(p, 'getState_PinName', 'pinName', '') || '').trim(),
      x: px,
      y: py,
      rotation: num(rd(p, 'getState_Rotation', 'rotation', null)),
    });
  }
  components.push({
    id: String(pid || ''),
    ref,
    x: num(rd(c, 'getState_X', 'x', null)),
    y: num(rd(c, 'getState_Y', 'y', null)),
    rotation: num(rd(c, 'getState_Rotation', 'rotation', 0)) || 0,
    bbox,
    pins,
  });
}

const wires = [];
const rawWires = (await eda.sch_PrimitiveWire.getAll()) || [];
for (const w of rawWires) {
  const line = rd(w, 'getState_Line', 'line', null);
  wires.push({
    id: String(rd(w, 'getState_PrimitiveId', 'primitiveId', '') || ''),
    net: String(rd(w, 'getState_Net', 'net', '') || ''),
    line,
  });
}

return {
  docType: d.documentType,
  pageUuid: d.uuid || null,
  unit: 'sch_10mil',
  sheet_bbox,
  components,
  netflags,
  wires,
};
"""


def enrich_pins_snapshot(raw):
    """为采集或离线传入的 pins 快照补充每个引脚的朝外方向与标准索引。"""
    comps = []
    for c in raw.get("components") or []:
        bbox = c.get("bbox")
        pins_out = []
        for p in c.get("pins") or []:
            px, py = float(p["x"]), float(p["y"])
            direction = p.get("dir") or infer_pin_direction(px, py, bbox, p.get("rotation"))
            pins_out.append({
                "id": str(p.get("id") or ""),
                "number": str(p.get("number") or "").strip(),
                "name": str(p.get("name") or "").strip(),
                "x": round(px, 3),
                "y": round(py, 3),
                "rotation": p.get("rotation"),
                "dir": direction,
            })
        comps.append({
            "id": str(c.get("id") or ""),
            "ref": str(c.get("ref") or "").strip(),
            "x": c.get("x"),
            "y": c.get("y"),
            "rotation": c.get("rotation", 0),
            "bbox": bbox,
            "pins": pins_out,
        })
    return {
        "schema_version": 1,
        "unit": raw.get("unit", "sch_10mil"),
        "pageUuid": raw.get("pageUuid"),
        "sheet_bbox": raw.get("sheet_bbox"),
        "components": comps,
        "netflags": raw.get("netflags") or [],
        "wires": raw.get("wires") or [],
    }


# ───────────────────────── 2. 模块化零重叠布局规划器 ─────────────────────────

def _rect_overlap(a, b, margin=0.0):
    return (
        (a[0] - margin) < (b[2] + margin)
        and (a[2] + margin) > (b[0] - margin)
        and (a[1] - margin) < (b[3] + margin)
        and (a[3] + margin) > (b[1] - margin)
    )


def _comp_dims(ref, comp_spec, snap_map):
    """返回 (width, height, origin_dx, origin_dy)，支持从真实快照或显式声明获取。"""
    if isinstance(comp_spec, dict) and "width" in comp_spec and "height" in comp_spec:
        w = float(comp_spec["width"])
        h = float(comp_spec["height"])
        return max(w, 20), max(h, 20), 0.0, 0.0
    sc = snap_map.get(ref)
    if sc and isinstance(sc.get("bbox"), (list, tuple)) and len(sc["bbox"]) == 4:
        b = [float(v) for v in sc["bbox"]]
        w = max(b[2] - b[0], 20)
        h = max(b[3] - b[1], 20)
        cx = (b[0] + b[2]) / 2
        cy = (b[1] + b[3]) / 2
        ox = float(sc["x"]) - cx if isinstance(sc.get("x"), (int, float)) else 0.0
        oy = float(sc["y"]) - cy if isinstance(sc.get("y"), (int, float)) else 0.0
        return w, h, ox, oy
    # 无实测 BBox 时按位号前缀给出保守占位尺寸（随后应回读复核）
    prefix = re.match(r"^[A-Za-z]+", ref or "")
    pfx = prefix.group(0).upper() if prefix else ""
    if pfx in ("U", "IC", "M"):
        return 160, 180, 0.0, 0.0
    if pfx in ("J", "CN", "CON", "H", "P"):
        return 100, 140, 0.0, 0.0
    if pfx in ("Q", "T", "K"):
        return 80, 80, 0.0, 0.0
    return 60, 40, 0.0, 0.0


def _resolve_module_overlaps(items, pad, grid):
    """确定性分离模块内器件碰撞，按主件固定、外围件沿挂靠方向向外推开。"""
    for _ in range(80):
        moved = False
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                ra = (a["cx"] - a["w"] / 2, a["cy"] - a["h"] / 2, a["cx"] + a["w"] / 2, a["cy"] + a["h"] / 2)
                rb = (b["cx"] - b["w"] / 2, b["cy"] - b["h"] / 2, b["cx"] + b["w"] / 2, b["cy"] + b["h"] / 2)
                if not _rect_overlap(ra, rb, margin=pad / 2):
                    continue
                ox = min(ra[2], rb[2]) - max(ra[0], rb[0]) + pad
                oy = min(ra[3], rb[3]) - max(ra[1], rb[1]) + pad
                # 优先移动非锚点件
                mover = b if not b.get("is_anchor") else (a if not a.get("is_anchor") else b)
                other = a if mover is b else b
                if ox <= oy:
                    sign = 1.0 if mover["cx"] >= other["cx"] else -1.0
                    mover["cx"] = snap_grid(mover["cx"] + sign * max(ox, grid), grid)
                else:
                    sign = 1.0 if mover["cy"] >= other["cy"] else -1.0
                    mover["cy"] = snap_grid(mover["cy"] + sign * max(oy, grid), grid)
                moved = True
        if not moved:
            break


def plan_schematic_layout(intent, pins_snapshot=None, rules=None):
    """按模块意图确定性生成零重叠原理图布局与模块框坐标。"""
    rules = rules or load_rules()
    aes = (rules.get("schematic") or {}).get("aesthetics") or {}
    scfg = ((rules.get("solver") or {}).get("sch")) or {}
    grid = float(intent.get("grid", scfg.get("grid_units", DEFAULT_GRID)))
    comp_gap = float(intent.get("component_gap", scfg.get("component_gap_units", 40)))
    frame_pad = float(intent.get("frame_padding", scfg.get("frame_padding_units", 50)))
    title_headroom = float(intent.get("title_headroom", scfg.get("title_headroom_units", 45)))
    module_gap = max(float(intent.get("module_gap", scfg.get("module_gap_units", 60))), float(aes.get("min_frame_gap_units", 20)) + 20)

    snap_map = {}
    sheet_bbox = intent.get("sheet_bbox")
    if pins_snapshot:
        if sheet_bbox is None:
            sheet_bbox = pins_snapshot.get("sheet_bbox")
        for c in pins_snapshot.get("components") or []:
            if c.get("ref"):
                snap_map[c["ref"]] = c
    if not sheet_bbox:
        sheet_bbox = [0, 0, 2200, 1500]
    sx0, sy0, sx1, sy1 = [float(v) for v in sheet_bbox]
    margin_x = float(intent.get("sheet_margin", scfg.get("sheet_margin_units", 60)))
    titlebar_h = float(intent.get("titlebar_height", scfg.get("titlebar_height_units", 140)))
    usable = [sx0 + margin_x, sy0 + titlebar_h, sx1 - margin_x, sy1 - margin_x]

    modules = intent.get("modules") or []
    if not modules:
        raise ValueError("布局意图缺少 modules 数组")

    module_boxes = []
    seen_refs = set()
    for idx, mod in enumerate(modules):
        m_id = str(mod.get("id") or f"MOD_{idx + 1}")
        title = str(mod.get("title") or m_id)
        subtitle = str(mod.get("subtitle") or "")
        color = str(mod.get("color") or "#2E86C1")
        row = int(mod.get("row", 0))
        col = int(mod.get("col", idx))

        local_items = []
        anchor = mod.get("anchor")
        anchor_w, anchor_h = 0.0, 0.0
        if anchor:
            aref = anchor if isinstance(anchor, str) else str(anchor.get("ref") or "")
            if not aref:
                raise ValueError(f"模块 {m_id} 的 anchor 缺少 ref")
            if aref in seen_refs:
                raise ValueError(f"重复声明器件位号：{aref}")
            seen_refs.add(aref)
            aw, ah, aox, aoy = _comp_dims(aref, anchor if isinstance(anchor, dict) else {}, snap_map)
            anchor_w, anchor_h = aw, ah
            arot = int(anchor.get("rotation", 0)) if isinstance(anchor, dict) else 0
            local_items.append({
                "ref": aref, "cx": 0.0, "cy": 0.0, "w": aw, "h": ah,
                "ox": aox, "oy": aoy, "rotation": arot, "is_anchor": True, "side": "center",
            })

        side_buckets = defaultdict(list)
        for sat in mod.get("components") or mod.get("satellites") or []:
            if isinstance(sat, str):
                sat = {"ref": sat, "side": "right"}
            ref = str(sat.get("ref") or "").strip()
            if not ref:
                raise ValueError(f"模块 {m_id} 存在无 ref 器件")
            if ref in seen_refs:
                raise ValueError(f"重复声明器件位号：{ref}")
            seen_refs.add(ref)
            side = str(sat.get("side") or "right").lower()
            if side not in ("left", "right", "up", "down", "center"):
                raise ValueError(f"器件 {ref} 的 side={side!r} 非法，允许 left/right/up/down/center")
            side_buckets[side].append(sat)

        # 按方位围绕主件自然排布（信号左进右出，电源向上，地向下）
        for side, sats in side_buckets.items():
            if side in ("left", "right"):
                total_h = sum(_comp_dims(s["ref"], s, snap_map)[1] for s in sats) + comp_gap * max(len(sats) - 1, 0)
                cur_y = total_h / 2
                for s in sats:
                    w, h, ox, oy = _comp_dims(s["ref"], s, snap_map)
                    cx = (anchor_w / 2 + comp_gap + w / 2) * (1.0 if side == "right" else -1.0)
                    cy = cur_y - h / 2
                    cur_y -= (h + comp_gap)
                    local_items.append({
                        "ref": s["ref"], "cx": snap_grid(cx, grid), "cy": snap_grid(cy, grid),
                        "w": w, "h": h, "ox": ox, "oy": oy,
                        "rotation": int(s.get("rotation", 0)), "is_anchor": False, "side": side,
                    })
            elif side in ("up", "down"):
                total_w = sum(_comp_dims(s["ref"], s, snap_map)[0] for s in sats) + comp_gap * max(len(sats) - 1, 0)
                cur_x = -total_w / 2
                for s in sats:
                    w, h, ox, oy = _comp_dims(s["ref"], s, snap_map)
                    cx = cur_x + w / 2
                    cur_x += (w + comp_gap)
                    cy = (anchor_h / 2 + comp_gap + h / 2) * (1.0 if side == "up" else -1.0)
                    local_items.append({
                        "ref": s["ref"], "cx": snap_grid(cx, grid), "cy": snap_grid(cy, grid),
                        "w": w, "h": h, "ox": ox, "oy": oy,
                        "rotation": int(s.get("rotation", 0)), "is_anchor": False, "side": side,
                    })
            else:
                cur_x = 0.0
                for s in sats:
                    w, h, ox, oy = _comp_dims(s["ref"], s, snap_map)
                    local_items.append({
                        "ref": s["ref"], "cx": snap_grid(cur_x + w / 2, grid), "cy": 0.0,
                        "w": w, "h": h, "ox": ox, "oy": oy,
                        "rotation": int(s.get("rotation", 0)), "is_anchor": False, "side": side,
                    })
                    cur_x += w + comp_gap

        _resolve_module_overlaps(local_items, comp_gap, grid)
        if local_items:
            min_x = min(it["cx"] - it["w"] / 2 for it in local_items)
            max_x = max(it["cx"] + it["w"] / 2 for it in local_items)
            min_y = min(it["cy"] - it["h"] / 2 for it in local_items)
            max_y = max(it["cy"] + it["h"] / 2 for it in local_items)
        else:
            min_x = max_x = min_y = max_y = 0.0
        box_w = snap_grid((max_x - min_x) + 2 * frame_pad, grid)
        box_h = snap_grid((max_y - min_y) + 2 * frame_pad + title_headroom, grid)
        # 将模块内相对坐标归一化到以左下角 (0, 0) 为原点
        for it in local_items:
            it["lx"] = snap_grid(it["cx"] - min_x + frame_pad, grid)
            it["ly"] = snap_grid(it["cy"] - min_y + frame_pad, grid)
        module_boxes.append({
            "id": m_id, "title": title, "subtitle": subtitle, "color": color,
            "row": row, "col": col, "width": box_w, "height": box_h,
            "items": local_items,
        })

    # 按行列装箱（行从上到下，列从左到右，符合从左上到右下的阅读习惯）
    rows_map = defaultdict(list)
    for mb in module_boxes:
        rows_map[mb["row"]].append(mb)
    ordered_rows = sorted(rows_map.keys())
    cur_top = usable[3]
    placements = []
    frames = []
    for r in ordered_rows:
        row_mods = sorted(rows_map[r], key=lambda m: (m["col"], m["id"]))
        row_h = max(m["height"] for m in row_mods)
        cur_left = usable[0]
        for mb in row_mods:
            fx0 = snap_grid(cur_left, grid)
            fy1 = snap_grid(cur_top, grid)
            fy0 = snap_grid(fy1 - mb["height"], grid)
            fx1 = snap_grid(fx0 + mb["width"], grid)
            frames.append({
                "id": mb["id"],
                "title": mb["title"],
                "subtitle": mb["subtitle"],
                "color": mb["color"],
                "bbox": [fx0, fy0, fx1, fy1],
                "top_left_xy": [fx0, fy1],
                "width": mb["width"],
                "height": mb["height"],
                "title_xy": [snap_grid(fx0 + 15, grid), snap_grid(fy1 - 22, grid)],
                "subtitle_xy": [snap_grid(fx0 + 15, grid), snap_grid(fy1 - 40, grid)],
            })
            for it in mb["items"]:
                gx = snap_grid(fx0 + it["lx"] + it["ox"], grid)
                gy = snap_grid(fy0 + it["ly"] + it["oy"], grid)
                gcx = snap_grid(fx0 + it["lx"], grid)
                gcy = snap_grid(fy0 + it["ly"], grid)
                sc = snap_map.get(it["ref"]) or {}
                placements.append({
                    "ref": it["ref"],
                    "id": sc.get("id") or None,
                    "module": mb["id"],
                    "x": gx,
                    "y": gy,
                    "rotation": it["rotation"],
                    "bbox": [
                        round(gcx - it["w"] / 2, 3),
                        round(gcy - it["h"] / 2, 3),
                        round(gcx + it["w"] / 2, 3),
                        round(gcy + it["h"] / 2, 3),
                    ],
                })
            cur_left = fx1 + module_gap
        cur_top -= (row_h + module_gap)

    # 最终自检：零器件重叠、零模块框重叠、图框越界检测
    comp_overlaps = []
    for i in range(len(placements)):
        for j in range(i + 1, len(placements)):
            if _rect_overlap(placements[i]["bbox"], placements[j]["bbox"], margin=0.0):
                comp_overlaps.append([placements[i]["ref"], placements[j]["ref"]])
    frame_overlaps = []
    for i in range(len(frames)):
        for j in range(i + 1, len(frames)):
            if _rect_overlap(frames[i]["bbox"], frames[j]["bbox"], margin=0.0):
                frame_overlaps.append([frames[i]["id"], frames[j]["id"]])
    out_of_sheet = []
    for f in frames:
        b = f["bbox"]
        if b[0] < usable[0] - 1e-3 or b[2] > usable[2] + 1e-3 or b[1] < usable[1] - 1e-3 or b[3] > usable[3] + 1e-3:
            out_of_sheet.append(f["id"])

    status = "PASS" if (not comp_overlaps and not frame_overlaps and not out_of_sheet) else "BLOCK"
    return {
        "schema_version": 1,
        "status": status,
        "grid": grid,
        "sheet_bbox": sheet_bbox,
        "usable_bbox": usable,
        "placements": placements,
        "frames": frames,
        "checks": {
            "component_overlaps": comp_overlaps,
            "frame_overlaps": frame_overlaps,
            "out_of_sheet_modules": out_of_sheet,
        },
        "recommendation": (
            "所有模块与器件零重叠且在图框内，可安全落图。"
            if status == "PASS"
            else "存在模块越界或重叠，建议扩大图幅、调整 row/col 排布或拆分为多页原理图。"
        ),
    }


# ───────────────────────── 3. 真实引脚自动正交避障连线 ─────────────────────────

def _build_pin_index(pins_snapshot):
    by_ref_num = {}
    by_ref_name = defaultdict(list)
    comp_bboxes = {}
    for c in pins_snapshot.get("components") or []:
        ref = str(c.get("ref") or "").strip().upper()
        if not ref:
            continue
        if isinstance(c.get("bbox"), (list, tuple)) and len(c["bbox"]) == 4:
            comp_bboxes[ref] = [float(v) for v in c["bbox"]]
        for p in c.get("pins") or []:
            rec = dict(p)
            rec["ref"] = ref
            if not rec.get("dir"):
                rec["dir"] = infer_pin_direction(float(p["x"]), float(p["y"]), comp_bboxes.get(ref), p.get("rotation"))
            pnum = str(p.get("number") or "").strip()
            pname = str(p.get("name") or "").strip()
            if pnum:
                if (ref, pnum.upper()) in by_ref_num:
                    raise ValueError(f"引脚编号歧义：{ref}.{pnum}，按实际单元或叠脚另行核对")
                by_ref_num[(ref, pnum.upper())] = rec
            if pname:
                by_ref_name[(ref, pname.upper())].append(rec)
    return by_ref_num, by_ref_name, comp_bboxes


def _resolve_pin_spec(token, by_ref_num, by_ref_name):
    m = PIN_TOKEN_RE.match(str(token or "").strip())
    if not m:
        raise ValueError(f"非法引脚标识：{token!r}（格式应为 Ref.PinNum，例如 U1.3）")
    ref = m.group(1).upper()
    pin_key = m.group(2).upper()
    if (ref, pin_key) in by_ref_num:
        return by_ref_num[(ref, pin_key)]
    cands = by_ref_name.get((ref, pin_key)) or []
    if len(cands) == 1:
        return cands[0]
    if len(cands) > 1:
        raise ValueError(f"引脚名 {token!r} 存在多个同名候选，请改用引脚号（如 {ref}.{cands[0]['number']}）")
    raise ValueError(f"在快照中未找到引脚：{token!r}（请先放好器件并用 read-pins 回读真实引脚）")


def _point_in_rect(x, y, rect, pad=0.0):
    return (rect[0] - pad) < x < (rect[2] + pad) and (rect[1] - pad) < y < (rect[3] + pad)


def _straight_tee(stubs, obstacles):
    """仅当三个出口沿各自正方向直接到达同一分支点时使用 T 形。"""
    if len(stubs) != 3 or len({s[2] for s in stubs}) != 3:
        return []
    x, y = [sorted(s[0][i] for s in stubs)[1] for i in range(2)]
    segs = []
    for (u,v), (sx,sy), direction in stubs:
        dx,dy = DIR_VEC[direction]
        if (x-u)*dy != (y-v)*dx or (x-u)*dx+(y-v)*dy <= 0 or (x-sx)*dx+(y-sy)*dy < 0:
            return []
        for l,b,r,t in obstacles:
            if ((dx and b<v<t and min(u,x)<r and max(u,x)>l)
                    or (dy and l<u<r and min(v,y)<t and max(v,y)>b)):
                return []
        segs.append([u,v,x,y])
    return segs


def _merge_collinear_segments(segs):
    """合并同网连续共线折线段，输出干净嵌套 4 元段数组。"""
    clean = []
    seen_edges = set()
    for s in segs:
        x1, y1, x2, y2 = [round(float(v), 3) for v in s]
        if abs(x1 - x2) < 1e-6 and abs(y1 - y2) < 1e-6:
            continue
        edge = tuple(sorted(((x1,y1),(x2,y2))))
        if edge in seen_edges:
            continue
        seen_edges.add(edge)
        clean.append((x1, y1, x2, y2))
    if len(clean) <= 1:
        return [list(s) for s in clean]

    # 按顶点度数仅在 degree==2 且共线时合并（保留 T 结端点不被合并掉）
    deg = defaultdict(int)
    for x1, y1, x2, y2 in clean:
        deg[(x1, y1)] += 1
        deg[(x2, y2)] += 1

    # 简单迭代合并
    segs_list = list(clean)
    changed = True
    while changed:
        changed = False
        deg = defaultdict(int)
        for x1, y1, x2, y2 in segs_list:
            deg[(x1, y1)] += 1
            deg[(x2, y2)] += 1
        for i in range(len(segs_list)):
            a = segs_list[i]
            ah = abs(a[1] - a[3]) < 1e-6
            av = abs(a[0] - a[2]) < 1e-6
            if not (ah or av):
                continue
            for j in range(i + 1, len(segs_list)):
                b = segs_list[j]
                bh = abs(b[1] - b[3]) < 1e-6
                bv = abs(b[0] - b[2]) < 1e-6
                if (ah and bh and abs(a[1] - b[1]) < 1e-6) or (av and bv and abs(a[0] - b[0]) < 1e-6):
                    pts_a = {(a[0], a[1]), (a[2], a[3])}
                    pts_b = {(b[0], b[1]), (b[2], b[3])}
                    shared = pts_a & pts_b
                    if len(shared) == 1:
                        mid = next(iter(shared))
                        if deg[mid] == 2:
                            p1 = next(iter(pts_a - shared))
                            p2 = next(iter(pts_b - shared))
                            segs_list[i] = (p1[0], p1[1], p2[0], p2[1])
                            segs_list.pop(j)
                            changed = True
                            break
            if changed:
                break
    return [[s[0], s[1], s[2], s[3]] for s in segs_list]


def _ortho_astar(start_xy, goal_xy, obstacles, grid, other_wire_pts, same_net_pts, bounds, weights=None, forbidden=()):
    """在原理图正交网格上跑避开器件本体与异网导线的 A* 寻路，返回格点折线。"""
    weights = weights or {}
    turn_pen = float(weights.get("turn_penalty", 0))
    same_disc = float(weights.get("same_net_discount", 1.0))
    cross_pen = float(weights.get("cross_wire_penalty", 2))
    def to_g(x, y):
        return (int(round(x / grid)), int(round(y / grid)))

    sx, sy = to_g(*start_xy)
    gx, gy = to_g(*goal_xy)
    min_gx, min_gy, max_gx, max_gy = bounds

    def blocked(ix, iy):
        if (ix, iy) == (sx, sy) or (ix, iy) == (gx, gy):
            return False
        if (ix, iy) in forbidden:
            return True
        wx, wy = ix * grid, iy * grid
        for rect in obstacles:
            if _point_in_rect(wx, wy, rect, pad=0.0):
                return True
        return False

    pq = [(abs(gx - sx) + abs(gy - sy), 0.0, sx, sy, -1)]
    best = {(sx, sy, -1): 0.0}
    parent = {}
    dirs = [(1, 0), (-1, 0), (0, 1), (0, -1)]
    expansions = 0
    max_exp = 25000

    while pq and expansions < max_exp:
        _, gcost, x, y, prev_d = heapq.heappop(pq)
        if gcost > best.get((x, y, prev_d), float("inf")) + 1e-9:
            continue
        if (x, y) == (gx, gy):
            path = []
            cur = (x, y, prev_d)
            while cur in parent:
                path.append((cur[0] * grid, cur[1] * grid))
                cur = parent[cur]
            path.append((sx * grid, sy * grid))
            path.reverse()
            return path
        expansions += 1
        for di, (dx, dy) in enumerate(dirs):
            nx, ny = x + dx, y + dy
            if nx < min_gx or nx > max_gx or ny < min_gy or ny > max_gy:
                continue
            if blocked(nx, ny):
                continue
            step = 1.0
            if prev_d != -1 and prev_d != di:
                step += turn_pen  # 偏好少拐弯
            if (nx, ny) in same_net_pts:
                step *= same_disc  # 鼓励汇入同网主干形成自然 T 结
            elif (nx, ny) in other_wire_pts:
                # 允许垂直跨线，但尽量少跨线
                step += cross_pen
            nc = gcost + step
            st = (nx, ny, di)
            if nc + 1e-9 < best.get(st, float("inf")):
                best[st] = nc
                parent[st] = (x, y, prev_d)
                h = abs(gx - nx) + abs(gy - ny)
                heapq.heappush(pq, (nc + h, nc, nx, ny, di))
    return None


def _pts_to_segs(pts):
    out = []
    for i in range(len(pts) - 1):
        x1, y1 = pts[i]
        x2, y2 = pts[i + 1]
        if abs(x1 - x2) > 1e-6 or abs(y1 - y2) > 1e-6:
            out.append([round(x1, 3), round(y1, 3), round(x2, 3), round(y2, 3)])
    return out


def _raster_segs_to_grid(segs, grid):
    pts = set()
    for x1, y1, x2, y2 in segs:
        gx1, gy1 = int(round(x1 / grid)), int(round(y1 / grid))
        gx2, gy2 = int(round(x2 / grid)), int(round(y2 / grid))
        if gx1 == gx2:
            lo, hi = sorted((gy1, gy2))
            for y in range(lo, hi + 1):
                pts.add((gx1, y))
        elif gy1 == gy2:
            lo, hi = sorted((gx1, gx2))
            for x in range(lo, hi + 1):
                pts.add((x, gy1))
    return pts


def _detect_four_way_junctions(segs):
    deg = defaultdict(int)
    for x1, y1, x2, y2 in segs:
        deg[(round(x1, 3), round(y1, 3))] += 1
        deg[(round(x2, 3), round(y2, 3))] += 1
    return [list(pt) for pt, d in deg.items() if d >= 4]


def route_schematic_connections(pins_snapshot, conn_spec, rules=None, expected=None):
    """基于真实引脚坐标确定性生成原理图连线、网络标签与电源/地旗落图计划。"""
    rules = rules or load_rules()
    aes = (rules.get("schematic") or {}).get("aesthetics") or {}
    scfg = ((rules.get("solver") or {}).get("sch")) or {}
    inset_ratio = float(aes.get("body_inset_ratio", 0))
    grid = float(conn_spec.get("grid", scfg.get("grid_units", DEFAULT_GRID)))
    stub_len = max(float(conn_spec.get("stub_len", scfg.get("stub_len_units", 20))), grid)
    max_direct = float(conn_spec.get("max_direct_dist", scfg.get("max_direct_dist_units", 360)))

    if pins_snapshot.get("unit", "sch_10mil") != "sch_10mil":
        raise ValueError("原理图引脚快照应为 sch_10mil 单位")
    by_ref_num, by_ref_name, comp_bboxes = _build_pin_index(pins_snapshot)
    # 收缩后的器件本体内核作为禁止穿线障碍（与 schematic_aesthetics_guard.py 口径一致）
    obstacles = []
    all_xs, all_ys = [], []
    for ref, b in comp_bboxes.items():
        w = max(b[2] - b[0], 0.0)
        h = max(b[3] - b[1], 0.0)
        ix = w * inset_ratio / 2
        iy = h * inset_ratio / 2
        obstacles.append([b[0] + ix, b[1] + iy, b[2] - ix, b[3] - iy])
        all_xs.extend([b[0], b[2]])
        all_ys.extend([b[1], b[3]])
    for c in pins_snapshot.get("components") or []:
        for p in c.get("pins") or []:
            all_xs.append(float(p["x"]))
            all_ys.append(float(p["y"]))
    if not all_xs:
        raise ValueError("引脚快照中没有可用器件或引脚")

    pad_g = 12
    bounds = (
        int(math.floor(min(all_xs) / grid)) - pad_g,
        int(math.floor(min(all_ys) / grid)) - pad_g,
        int(math.ceil(max(all_xs) / grid)) + pad_g,
        int(math.ceil(max(all_ys) / grid)) + pad_g,
    )

    netflags_out = []
    labels_out = []
    wires_out = []
    other_wire_pts = set()
    net_owner = {}
    flag_rects = []
    warnings = []
    errors = []

    def _to_g(x, y):
        return (int(round(float(x) / grid)), int(round(float(y) / grid)))

    # 预登记全部器件引脚端点，防止任何导线/网络旗擦碰异网或未连引脚
    all_pin_nets = {}

    def claim(p, net):
        key = p["ref"], str(p["number"])
        if not net or not key[1]:
            raise ValueError("引脚编号或网名为空")
        if key in all_pin_nets and all_pin_nets[key] != net:
            raise ValueError(f"{key[0]}.{key[1]} 被分配给多个网络 {all_pin_nets[key]} / {net}")
        all_pin_nets[key] = net

    for item in conn_spec.get("power") or []:
        pin_tok = item["pin"] if isinstance(item, dict) else item[0]
        net = str(item["net"] if isinstance(item, dict) else item[1]).strip()
        p = _resolve_pin_spec(pin_tok, by_ref_num, by_ref_name)
        claim(p, net)
    for item in conn_spec.get("gnd") or []:
        pin_tok = item["pin"] if isinstance(item, dict) else item[0]
        net = str((item.get("net") if isinstance(item, dict) else (item[1] if len(item) > 1 else "GND")) or "GND").strip()
        p = _resolve_pin_spec(pin_tok, by_ref_num, by_ref_name)
        claim(p, net)
    for item in conn_spec.get("labels") or []:
        pin_tok = item["pin"] if isinstance(item, dict) else item[0]
        net = str(item["net"] if isinstance(item, dict) else item[1]).strip()
        p = _resolve_pin_spec(pin_tok, by_ref_num, by_ref_name)
        claim(p, net)
    for idx, grp in enumerate(conn_spec.get("connect") or []):
        pins_tok = grp if isinstance(grp, list) else (grp.get("pins") or [])
        net_name = "" if isinstance(grp, list) else str(grp.get("net") or "").strip()
        resolved_tmp = [_resolve_pin_spec(t, by_ref_num, by_ref_name) for t in pins_tok]
        if resolved_tmp:
            an = net_name or f"NET_{resolved_tmp[0]['ref']}_{resolved_tmp[0]['number']}"
            for p in resolved_tmp:
                claim(p, an)

    if not all_pin_nets:
        raise ValueError("未声明任何待连接的引脚")
    if expected is not None:
        # 仅对本批直接声明的引脚做双向精确比较，不从求解结果反推设计意图。
        if (not isinstance(expected, dict) or not expected
                or not all(n.strip() == n and n and isinstance(pp, list) and pp for n, pp in expected.items())):
            raise ValueError("本批预期应为非空 {网名: [位号.脚号, ...]}，不嵌套 nets")
        wanted = {}
        for name, pins in expected.items():
            for token in pins:
                pin = _norm_pin_token(token)
                if pin in wanted:
                    raise ValueError(f"预期引脚重复：{pin}")
                wanted[pin] = name
        actual = {f"{r}.{n.upper()}": net for (r, n), net in all_pin_nets.items()}
        for pin in sorted(set(wanted) | set(actual)):
            if wanted.get(pin) != actual.get(pin):
                errors.append(f"本批引脚 {pin} 预期 {wanted.get(pin)}，连接声明 {actual.get(pin)}")
    if not math.isfinite(grid) or grid <= 0:
        raise ValueError("原理图栅格须为正数")
    pin_cells = {}
    # 预登记所有竖直引脚首格直出占位，防止并排竖直引脚水平折出互相穿越
    for c in pins_snapshot.get("components") or []:
        ref = str(c.get("ref") or "").strip().upper()
        for p in c.get("pins") or []:
            gp = _to_g(p["x"], p["y"])
            pnet = all_pin_nets.get((ref, str(p.get("number") or "")), f"__UNCONN_{ref}_{p.get('number')}__")
            if (gp in pin_cells and pin_cells[gp] != pnet
                    and (pnet in all_pin_nets.values() or pin_cells[gp] in all_pin_nets.values())):
                errors.append(f"引脚落在同一栅格 {gp}：{pin_cells[gp]} / {pnet}，复核真实坐标或细化栅格")
            pin_cells[gp] = pnet
            net_owner[gp] = pnet
            if p.get("dir") in ("up", "down") and (ref, str(p.get("number") or "")) in all_pin_nets:
                dy_g = 1 if p["dir"] == "up" else -1
                ngp = (gp[0], gp[1] + dy_g)
                if ngp not in net_owner:
                    net_owner[ngp] = pnet

    if expected is not None:
        # 旧线、旗均作为已占通道。未命名导线不能靠空串判为同网。
        for i, wire in enumerate(pins_snapshot.get("wires") or []):
            segments = _flatten_wire_segments(wire.get("line"))
            if not segments or any(x != u and y != v for x, y, u, v in segments):
                raise ValueError("旧线缺几何或非正交，请转旧图局部复核")
            for pt in _raster_segs_to_grid(segments, grid):
                net_owner[pt] = ("old_wire", i)
        for i, flag in enumerate(pins_snapshot.get("netflags") or []):
            net_owner[_to_g(flag["x"], flag["y"])] = ("old_flag", i)

    def _pts_conflict(pts, net, ignore_start=None):
        for gx, gy in pts:
            if ignore_start is not None and (gx, gy) == ignore_start:
                continue
            own = net_owner.get((gx, gy))
            if own is not None and own != net:
                return True
            wx, wy = gx * grid, gy * grid
            for ob in obstacles:
                if _point_in_rect(wx, wy, ob, pad=0.0):
                    return True
        return False

    _sch_aest = load_rules().get("schematic", {}).get("aesthetics", {})
    _flag_hw = float(_sch_aest.get("netflag_half_width_units", 10))
    _flag_h = float(_sch_aest.get("netflag_height_units", 22))

    def _flag_box_ok(fx, fy, flag_type, net):
        # 估算电源/地旗符号近似包络（从 design-rules.json 读取，避开器件本体和其他网络旗）
        if flag_type == "Power":
            fb = [fx - _flag_hw, fy + 1.0, fx + _flag_hw, fy + _flag_h]
        else:
            fb = [fx - _flag_hw, fy - _flag_h, fx + _flag_hw, fy - 1.0]
        for ob in obstacles:
            if _rect_overlap(fb, ob, margin=-1.0):
                return False
        for old_fb, old_net in flag_rects:
            if old_net != net and _rect_overlap(fb, old_fb, margin=0.0):
                return False
        return True

    def _register_segs(segs, net):
        pts = _raster_segs_to_grid(segs, grid)
        for pt in pts:
            if pt not in net_owner:
                net_owner[pt] = net
        other_wire_pts.update(pts)
        return pts

    def make_stub(pin_rec, length=stub_len):
        px, py = float(pin_rec["x"]), float(pin_rec["y"])
        dx, dy = DIR_VEC.get(pin_rec["dir"], (1.0, 0.0))
        sx = snap_grid(px + dx * length, grid)
        sy = snap_grid(py + dy * length, grid)
        return (round(px, 3), round(py, 3)), (sx, sy), pin_rec["dir"]

    def make_label_segs(pin_rec, net):
        """生成标签引出线：水平引脚直出，竖直引脚先竖出再折出水平段使网络名标签天然 0° 水平正向。"""
        px, py = round(float(pin_rec["x"]), 3), round(float(pin_rec["y"]), 3)
        p_g = _to_g(px, py)
        d = pin_rec["dir"]
        if d in ("left", "right"):
            dx = 1.0 if d == "right" else -1.0
            for mult in (stub_len, grid, stub_len + grid, stub_len + 2 * grid):
                sx = snap_grid(px + dx * mult, grid)
                segs = [[px, py, sx, py]]
                if not _pts_conflict(_raster_segs_to_grid(segs, grid), net, ignore_start=p_g):
                    return segs, (sx, py)
            errors.append(f"{pin_rec['ref']}.{pin_rec['number']} ({net}) 水平标签引出受阻，移开邻件后重算")
            return [], (px, py)
        # 竖直引脚（up/down）：优先竖出 1 格 + 水平折出 2 格（自动尝试左/右避障）
        dy = 1.0 if d == "up" else -1.0
        for v_len in (grid, 2 * grid, 3 * grid):
            my = snap_grid(py + dy * v_len, grid)
            for h_sign in (1.0, -1.0):
                hx = snap_grid(px + h_sign * max(2 * grid, stub_len), grid)
                segs = [[px, py, px, my], [px, my, hx, my]]
                if not _pts_conflict(_raster_segs_to_grid(segs, grid), net, ignore_start=p_g):
                    return segs, (hx, my)
        sy = snap_grid(py + dy * stub_len, grid)
        segs = [[px, py, px, sy]]
        if _pts_conflict(_raster_segs_to_grid(segs, grid), net, ignore_start=p_g):
            errors.append(f"{pin_rec['ref']}.{pin_rec['number']} ({net}) 竖直标签引出受阻，移开邻件后重算")
            return [], (px, py)
        return segs, (px, sy)

    def place_flag_safe(pin_rec, net, flag_type):
        """为电源/地旗搜索零异网冲突、不压器件本体的安全引出路径与挂旗坐标。"""
        px, py = round(float(pin_rec["x"]), 3), round(float(pin_rec["y"]), 3)
        p_g = _to_g(px, py)
        d = pin_rec["dir"]
        want_dir = "up" if flag_type == "Power" else "down"
        vy = grid if flag_type == "Power" else -grid

        candidates = []
        if d == want_dir:
            # 直接沿引脚方向外延（由短到长）
            for l in (stub_len, grid, 3 * grid, 4 * grid):
                sx, sy = snap_grid(px, grid), snap_grid(py + (1.0 if want_dir == "up" else -1.0) * l, grid)
                candidates.append(([[px, py, sx, sy]], sx, sy))
            # 若垂直方向紧邻异网/器件，尝试先竖出 1 格再水平错开
            for h_off in (2 * grid, -2 * grid, 3 * grid, -3 * grid):
                my = snap_grid(py + (1.0 if want_dir == "up" else -1.0) * grid, grid)
                fx = snap_grid(px + h_off, grid)
                candidates.append(([[px, py, px, my], [px, my, fx, my]], fx, my))
        elif d in ("left", "right"):
            dx = 1.0 if d == "right" else -1.0
            # 优先水平直出并在末端挂旗（不乱拐撞相邻脚），其次尝试错开外延后再微拐
            for l in (stub_len, grid, 3 * grid, 4 * grid, 5 * grid, 6 * grid):
                sx = snap_grid(px + dx * l, grid)
                # 方案 1：直接水平末端挂旗（零竖向侵占相邻 10mil 间距脚！）
                candidates.append(([[px, py, sx, py]], sx, py))
                # 方案 2：水平外延后再沿旗方向微拐 1 格
                fy = snap_grid(py + vy, grid)
                candidates.append(([[px, py, sx, py], [sx, py, sx, fy]], sx, fy))
        else:
            # 反向引脚（如 down 脚要接 Power，或 up 脚要接 Ground）：先直出 1 格，再水平错开，再按需微拐
            dy = 1.0 if d == "up" else -1.0
            for v_out in (grid, 2 * grid):
                my = snap_grid(py + dy * v_out, grid)
                for h_off in (2 * grid, -2 * grid, 3 * grid, -3 * grid, 4 * grid, -4 * grid):
                    fx = snap_grid(px + h_off, grid)
                    candidates.append(([[px, py, px, my], [px, my, fx, my]], fx, my))

        # 第一优先级：路径零异网冲突 + 旗子包络不压件不叠异网旗
        for segs, fx, fy in candidates:
            pts = _raster_segs_to_grid(segs, grid)
            if not _pts_conflict(pts, net, ignore_start=p_g) and _flag_box_ok(fx, fy, flag_type, net):
                return _merge_collinear_segments(segs), fx, fy
        # 第二优先级：至少保证路径零异网冲突（绝不串网！）
        for segs, fx, fy in candidates:
            pts = _raster_segs_to_grid(segs, grid)
            if not _pts_conflict(pts, net, ignore_start=p_g):
                return _merge_collinear_segments(segs), fx, fy
        # 兜底：报错不静默串网
        errors.append(f"{flag_type} 旗 {pin_rec['ref']}.{pin_rec['number']}({net}) 周围通道完全被异网封堵，无法零冲突挂旗")
        segs, fx, fy = candidates[0]
        return _merge_collinear_segments(segs), fx, fy

    # 1) 优先处理显式网络标签（先占住密脚信号短线，防后续电源/地旗弯折误撞）
    for item in conn_spec.get("labels") or []:
        pin_tok = item["pin"] if isinstance(item, dict) else item[0]
        net = str(item["net"] if isinstance(item, dict) else item[1]).strip()
        p = _resolve_pin_spec(pin_tok, by_ref_num, by_ref_name)
        segs, (lx, ly) = make_label_segs(p, net)
        wires_out.append({"net": net, "logical_net": net, "kind": "label_stub", "segments": segs})
        labels_out.append({"net": net, "x": lx, "y": ly, "rotation": 0, "pin": f"{p['ref']}.{p['number']}"})
        _register_segs(segs, net)

    # 2) 电源旗（零异网冲突自动避障，避 SC-07 导线不传重复 net）
    for item in conn_spec.get("power") or []:
        pin_tok = item["pin"] if isinstance(item, dict) else item[0]
        net = str(item["net"] if isinstance(item, dict) else item[1]).strip()
        p = _resolve_pin_spec(pin_tok, by_ref_num, by_ref_name)
        segs, fx, fy = place_flag_safe(p, net, "Power")
        netflags_out.append({
            "flagType": "Power", "net": net, "x": fx, "y": fy, "rotation": 0,
            "pin": f"{p['ref']}.{p['number']}",
        })
        flag_rects.append(([fx - _flag_hw, fy + 1.0, fx + _flag_hw, fy + _flag_h], net))
        wires_out.append({
            "net": "",  # SC-07：已挂 netflag 的导线省略 net 参数
            "logical_net": net,
            "kind": "power_stub",
            "segments": segs,
        })
        _register_segs(segs, net)

    # 3) 地旗（严格传 'Ground' 避 SC-09，零异网冲突自动避障，导线省略 net 避 SC-07）
    for item in conn_spec.get("gnd") or []:
        pin_tok = item["pin"] if isinstance(item, dict) else item[0]
        net = str((item.get("net") if isinstance(item, dict) else (item[1] if len(item) > 1 else "GND")) or "GND").strip()
        p = _resolve_pin_spec(pin_tok, by_ref_num, by_ref_name)
        segs, fx, fy = place_flag_safe(p, net, "Ground")
        netflags_out.append({
            "flagType": "Ground", "net": net, "x": fx, "y": fy, "rotation": 0,
            "pin": f"{p['ref']}.{p['number']}",
        })
        flag_rects.append(([fx - _flag_hw, fy - _flag_h, fx + _flag_hw, fy - 1.0], net))
        wires_out.append({
            "net": "",  # SC-07
            "logical_net": net,
            "kind": "gnd_stub",
            "segments": segs,
        })
        _register_segs(segs, net)

    # 4) 引脚组直连（短距正交避障寻路，超距/遇阻自动降级为同名短标签，零悬空）
    for idx, grp in enumerate(conn_spec.get("connect") or []):
        if isinstance(grp, list):
            pins_tok = grp
            net_name = ""
            force_direct = False
        else:
            pins_tok = grp.get("pins") or []
            net_name = str(grp.get("net") or "").strip()
            force_direct = bool(grp.get("force_direct", False))
        if len(pins_tok) < 2:
            errors.append(f"connect[{idx}] 引脚数少于 2：{pins_tok}")
            continue
        resolved = [_resolve_pin_spec(t, by_ref_num, by_ref_name) for t in pins_tok]
        stubs = [make_stub(p) for p in resolved]
        xs = [s[1][0] for s in stubs]
        ys = [s[1][1] for s in stubs]
        span = (max(xs) - min(xs)) + (max(ys) - min(ys))

        auto_net = net_name or f"NET_{resolved[0]['ref']}_{resolved[0]['number']}"
        if not force_direct and span > max_direct:
            for p in resolved:
                segs, (lx, ly) = make_label_segs(p, auto_net)
                wires_out.append({"net": auto_net, "logical_net": auto_net, "kind": "auto_label_split", "segments": segs})
                labels_out.append({"net": auto_net, "x": lx, "y": ly, "rotation": 0, "pin": f"{p['ref']}.{p['number']}"})
                _register_segs(segs, auto_net)
            warnings.append(f"网络 {auto_net} 跨度 {span:.1f} > {max_direct:.1f}，已自动转为短引出线 + 同名网络标签（避免满屏长飞线）")
            continue

        # 使用最小生成树顺序逐段正交 A* 接入同网主干
        connected_idx = [0]
        remaining_idx = list(range(1, len(resolved)))
        net_segs = []
        for (px, py), (sx, sy), _ in stubs:
            net_segs.append([px, py, sx, sy])
        same_net_pts = _raster_segs_to_grid(net_segs, grid)
        # 检查初始 stub 是否与异网冲突，若有冲突直接降级为安全标签
        fallback_to_labels = False
        for p, ((px, py), (sx, sy), _) in zip(resolved, stubs):
            if _pts_conflict(_raster_segs_to_grid([[px, py, sx, sy]], grid), auto_net, ignore_start=_to_g(px, py)):
                fallback_to_labels = True
                break

        tee = _straight_tee(stubs, obstacles) if not fallback_to_labels else []
        if tee and not _pts_conflict(_raster_segs_to_grid(tee, grid), auto_net):
            net_segs = tee
            remaining_idx.clear()

        while remaining_idx and not fallback_to_labels:
            best_pair = None
            best_d = float("inf")
            for ci in connected_idx:
                for ri in remaining_idx:
                    d_m = abs(stubs[ci][1][0] - stubs[ri][1][0]) + abs(stubs[ci][1][1] - stubs[ri][1][1])
                    if d_m < best_d:
                        best_d = d_m
                        best_pair = (ci, ri)
            ci, ri = best_pair
            path = _ortho_astar(stubs[ci][1], stubs[ri][1], obstacles, grid, other_wire_pts, same_net_pts, bounds, weights=scfg,
                                forbidden={pt for pt, owner in net_owner.items() if owner != auto_net})
            if path is None:
                fallback_to_labels = True
                break
            psegs = _pts_to_segs(path)
            if _pts_conflict(_raster_segs_to_grid(psegs, grid), auto_net):
                fallback_to_labels = True
                break
            net_segs.extend(psegs)
            same_net_pts |= _raster_segs_to_grid(psegs, grid)
            connected_idx.append(ri)
            remaining_idx.remove(ri)

        if fallback_to_labels:
            if force_direct:
                errors.append(f"网络 {auto_net} 被器件本体或异网阻挡，正交避障直连失败")
                continue
            for p in resolved:
                segs, (lx, ly) = make_label_segs(p, auto_net)
                wires_out.append({"net": auto_net, "logical_net": auto_net, "kind": "blocked_label_fallback", "segments": segs})
                labels_out.append({"net": auto_net, "x": lx, "y": ly, "rotation": 0, "pin": f"{p['ref']}.{p['number']}"})
                _register_segs(segs, auto_net)
            warnings.append(f"网络 {auto_net} 通道受阻，已自动降级为短引出线 + 网络标签")
            continue

        merged = _merge_collinear_segments(net_segs)
        four_ways = _detect_four_way_junctions(merged)
        if four_ways:
            warnings.append(f"网络 {auto_net} 检测到四通节点 {four_ways}，请复核是否可错开 1 格为双 T 结")
        wires_out.append({
            "net": net_name,
            "logical_net": auto_net,
            "kind": "direct_route",
            "pins": [f"{p['ref']}.{p['number']}" for p in resolved],
            "segments": merged,
        })
        _register_segs(merged, auto_net)

    # 5) 离线异网串网硬自检：任意两个不同 logical_net 共享栅格点即报 BLOCK 阻断落图
    grid_net_seen = {}
    shorted_pairs = set()
    for w in wires_out:
        lnet = w.get("logical_net") or ""
        for x1, y1, x2, y2 in w["segments"]:
            if x1 != x2 and y1 != y2:
                errors.append(f"{lnet} 非正交段 {(x1, y1, x2, y2)}，复核引脚栅格后重算")
        for pt in _raster_segs_to_grid(w.get("segments") or [], grid):
            if isinstance(net_owner.get(pt), tuple):
                errors.append(f"{lnet} 触及旧图元 {net_owner[pt]} 栅格 {pt}，请复核后局部接线")
            prev = grid_net_seen.get(pt)
            if prev is not None and prev != lnet:
                shorted_pairs.add(tuple(sorted((prev, lnet))))
            else:
                grid_net_seen[pt] = lnet
    for a_net, b_net in sorted(shorted_pairs):
        errors.append(f"离线几何串网拦截：逻辑网 {a_net} 与 {b_net} 存在重合栅格点，已阻断落图")

    status = "PASS" if not errors else "BLOCK"
    return {
        "schema_version": 1,
        "status": status,
        "grid": grid,
        "summary": {
            "netflags": len(netflags_out),
            "labels": len(labels_out),
            "wire_groups": len(wires_out),
            "segment_count": sum(len(w["segments"]) for w in wires_out),
            "warnings": len(warnings),
            "errors": len(errors),
        },
        "netflags": netflags_out,
        "labels": labels_out,
        "wires": wires_out,
        "warnings": warnings,
        "errors": errors,
    }


# ───────────────────────── 4. Golden Netlist 预期网表门禁 ─────────────────────────

def _norm_pin_token(tok):
    m = PIN_TOKEN_RE.match(str(tok or "").strip())
    if not m:
        raise ValueError(f"无法解析引脚标识：{tok!r}（应为 Ref.PinNum）")
    return f"{m.group(1).upper()}.{m.group(2).upper()}"


def extract_nets_map(raw):
    """兼容多种网表格式：
      1) 简单映射 {"3V3": ["U1.1", "C1.1"]} 或 {"nets": {...}}
      2) sch_snapshot.py 导出的 JSON（含 nets: {"3V3": ["U1.1(VCC)", ...]}）
      3) 嘉立创 EDA 原生 sch_Netlist.getNetlist() 返回的对象或 JSON 字符串（含 components）
    返回 {net_name: set(norm_pin_tokens)} 及全量器件引脚集合。
    """
    if isinstance(raw, str):
        raw = json.loads(raw)
    if not isinstance(raw, dict):
        raise ValueError("网表输入必须为 JSON 对象")

    nets = defaultdict(set)
    all_pins = set()

    if "components" in raw and isinstance(raw["components"], dict):
        # 原始 EDA sch_Netlist.getNetlist() 格式
        for gid, c in raw["components"].items():
            pr = c.get("props") or {}
            ref = str(pr.get("Designator") or gid).strip().upper()
            for pnum, pi in (c.get("pinInfoMap") or {}).items():
                tok = f"{ref}.{str(pnum).strip().upper()}"
                all_pins.add(tok)
                net = str((pi or {}).get("net") or "").strip()
                nets[net].add(tok)
        return dict(nets), all_pins

    src = raw.get("nets") if isinstance(raw.get("nets"), dict) else raw
    for net, plist in src.items():
        if not isinstance(plist, list):
            continue
        net_s = str(net or "").strip()
        for item in plist:
            tok = _norm_pin_token(item)
            all_pins.add(tok)
            nets[net_s].add(tok)
    return dict(nets), all_pins


def verify_golden_netlist(expected_raw, actual_raw):
    """比对预期网表与实际网表，100% 精准检出断线、分裂、串网与多余支路。"""
    exp_nets, exp_pins = extract_nets_map(expected_raw)
    act_nets, act_pins = extract_nets_map(actual_raw)

    if not any(k and v for k, v in exp_nets.items()):
        raise ValueError("预期网表没有有效网络，请先独立声明目标引脚集合")
    for title, nets in (("预期", exp_nets), ("实际", act_nets)):
        owners = {}
        for name, pins in nets.items():
            for pin in sorted(pins):
                if pin in owners:
                    raise ValueError(f"{title}网表引脚 {pin} 同时属于 {owners[pin]} 和 {name}")
                owners[pin] = name

    # 过滤掉空网名键中的悬空引脚（单独记录）
    pin_to_act_net = {}
    act_valid_nets = {}
    for net, pset in act_nets.items():
        if not net:
            continue
        act_valid_nets[net] = set(pset)
        for p in pset:
            pin_to_act_net[p] = net

    findings = []

    def add_finding(code, severity, net, detail, suggested_action):
        findings.append({
            "code": code,
            "severity": severity,
            "net": net,
            "detail": detail,
            "suggested_action": suggested_action,
        })

    # 记录每个实际网被哪些预期网覆盖（用于检测串网 SHORTED_NET）
    act_net_claimed_by = defaultdict(list)

    for enet, epset in sorted(exp_nets.items()):
        if not enet or not epset:
            continue
        present_by_act = defaultdict(list)
        missing_or_floating = []
        for pin in sorted(epset):
            anet = pin_to_act_net.get(pin)
            if not anet:
                missing_or_floating.append(pin)
                continue
            # 单脚孤立网（且预期网要求 >=2 脚）同样是断线！
            if len(epset) >= 2 and len(act_valid_nets.get(anet, set())) <= 1:
                missing_or_floating.append(pin)
                continue
            present_by_act[anet].append(pin)

        for pin in missing_or_floating:
            reason = "在实际网表中不存在该引脚/器件" if pin not in act_pins else "在实际网表中悬空（单脚孤立或空网）"
            add_finding(
                "SCH.NET.DISCONNECTED_PIN",
                "BLOCK",
                enet,
                f"断线：预期网 {enet} 的引脚 {pin} {reason}",
                f"检查 {pin} 附近导线端点是否精准吸附到真实引脚坐标，或使用 sch_builder.py route-connections 重新连接 {pin} 到 {enet}",
            )

        if len(present_by_act) > 1:
            parts_desc = ", ".join(f"{k}:{sorted(v)}" for k, v in sorted(present_by_act.items()))
            add_finding(
                "SCH.NET.SPLIT_NET",
                "BLOCK",
                enet,
                f"漏连/网分裂：预期网 {enet} 被拆成 {len(present_by_act)} 段（{parts_desc}）",
                f"使用 sch_builder.py route-connections 将各分段主干引脚互联或统一挂同名网络标签 {enet}",
            )

        for anet, matched_pins in present_by_act.items():
            act_net_claimed_by[anet].append((enet, matched_pins))

        # 若完整落在一个实际网中，检查是否混入了未在预期中声明的多余引脚
        if len(present_by_act) == 1:
            anet = next(iter(present_by_act.keys()))
            if not AUTO_NET_RE.match(enet) and not AUTO_NET_RE.match(anet) and enet.upper() != anet.upper():
                add_finding(
                    "SCH.NET.NAME_MISMATCH",
                    "WARN",
                    enet,
                    f"网络名不一致：预期网 {enet} 实际命名为 {anet}（引脚连通集合匹配）",
                    f"如需保持语义一致，请将实际网络 {anet} 重命名为 {enet}",
                )

    # 检测串网（两个不同预期网落入同一个实际网）
    for anet, claims in sorted(act_net_claimed_by.items()):
        if len(claims) > 1:
            names = [c[0] for c in claims]
            detail_map = ", ".join(f"{en}({','.join(ps)})" for en, ps in claims)
            add_finding(
                "SCH.NET.SHORTED_NET",
                "BLOCK",
                anet,
                f"串网/误短接：实际网 {anet} 同时包含多个本应隔离的预期网：{detail_map}",
                f"检查 {anet} 是否存在误打节点、错贴同名网络标签或导线误碰引脚，断开 {' / '.join(names)} 间短接",
            )
        elif len(claims) == 1:
            enet, _ = claims[0]
            extras = sorted(act_valid_nets[anet] - exp_nets[enet])
            if extras:
                add_finding(
                    "SCH.NET.EXTRA_PIN",
                    "BLOCK",
                    enet,
                    f"多余支路：实际网 {anet}（对应预期 {enet}）多出未预期引脚 {extras}",
                    f"核实 {extras} 是否误连至 {enet}，若为设计新增请更新预期网表，否则断开该支路",
                )

    blocks = [f for f in findings if f["severity"] == "BLOCK"]
    warns = [f for f in findings if f["severity"] == "WARN"]
    return {
        "schema_version": 1,
        "status": "PASS" if not blocks else "BLOCK",
        "summary": {
            "expected_nets": len([k for k, v in exp_nets.items() if k and v]),
            "actual_nets": len(act_valid_nets),
            "expected_pins": len(exp_pins),
            "block_count": len(blocks),
            "warn_count": len(warns),
        },
        "findings": findings,
    }


# ───────────────────────── 5. 整簇同步平移计划 ─────────────────────────

def _flatten_wire_segments(line):
    """兼容扁平 [x1,y1,x2,y2,...] 与嵌套 [[x1,y1,x2,y2], ...] 两种导线格式。"""
    if not isinstance(line, list) or not line:
        return []
    if isinstance(line[0], (list, tuple)):
        return [[float(v) for v in seg] for seg in line if isinstance(seg, (list, tuple)) and len(seg) >= 4]
    segs = []
    for i in range(0, len(line) - 3, 2):
        segs.append([float(line[i]), float(line[i + 1]), float(line[i + 2]), float(line[i + 3])])
    return segs


def plan_move_cluster(pins_snapshot, refs, dx, dy, grid=DEFAULT_GRID):
    """计算指定器件集合的整簇同步平移（器件 + 内部导线 + 关联电源地旗），防止单挪扯断线。"""
    target_refs = {r.strip().upper() for r in refs if r.strip()}
    if not target_refs:
        raise ValueError("move-cluster 必须提供至少一个器件位号")
    dx = snap_grid(dx, grid)
    dy = snap_grid(dy, grid)

    comp_moves = []
    cluster_pts = set()
    cluster_bboxes = []
    found_refs = set()
    for c in pins_snapshot.get("components") or []:
        ref = str(c.get("ref") or "").strip().upper()
        if ref not in target_refs:
            continue
        found_refs.add(ref)
        comp_moves.append({
            "id": c.get("id"),
            "ref": ref,
            "from": [c.get("x"), c.get("y")],
            "to": [round(float(c["x"]) + dx, 3), round(float(c["y"]) + dy, 3)],
        })
        if isinstance(c.get("bbox"), (list, tuple)) and len(c["bbox"]) == 4:
            cluster_bboxes.append([float(v) for v in c["bbox"]])
        for p in c.get("pins") or []:
            cluster_pts.add((round(float(p["x"]), 1), round(float(p["y"]), 1)))

    missing = sorted(target_refs - found_refs)
    if missing:
        raise ValueError(f"快照中未找到以下器件：{missing}")

    # 计算簇包络，用于识别内部连通导线和附着在簇内的电源/地旗
    cpad = float(((load_rules().get("solver") or {}).get("sch") or {}).get("cluster_pad_units", 60))
    if cluster_bboxes:
        cb = [
            min(b[0] for b in cluster_bboxes) - cpad,
            min(b[1] for b in cluster_bboxes) - cpad,
            max(b[2] for b in cluster_bboxes) + cpad,
            max(b[3] for b in cluster_bboxes) + cpad,
        ]
    else:
        xs = [p[0] for p in cluster_pts] or [0.0]
        ys = [p[1] for p in cluster_pts] or [0.0]
        cb = [min(xs) - cpad, min(ys) - cpad, max(xs) + cpad, max(ys) + cpad]

    wire_moves = []
    external_wires_to_reroute = []
    moved_wire_pts = set(cluster_pts)
    for w in pins_snapshot.get("wires") or []:
        segs = _flatten_wire_segments(w.get("line"))
        if not segs:
            continue
        pts = [(s[0], s[1]) for s in segs] + [(s[2], s[3]) for s in segs]
        in_flags = [_point_in_rect(px, py, cb, pad=0.0) for px, py in pts]
        if all(in_flags):
            new_segs = [[round(s[0] + dx, 3), round(s[1] + dy, 3), round(s[2] + dx, 3), round(s[3] + dy, 3)] for s in segs]
            wire_moves.append({"id": w.get("id"), "net": w.get("net") or "", "new_segments": new_segs})
            for px, py in pts:
                moved_wire_pts.add((round(px, 1), round(py, 1)))
        elif any(in_flags):
            external_wires_to_reroute.append({"id": w.get("id"), "net": w.get("net") or ""})

    flag_moves = []
    for nf in pins_snapshot.get("netflags") or []:
        nx, ny = nf.get("x"), nf.get("y")
        if nx is None or ny is None:
            continue
        if (round(float(nx), 1), round(float(ny), 1)) in moved_wire_pts or _point_in_rect(float(nx), float(ny), cb, pad=0.0):
            flag_moves.append({
                "id": nf.get("id"),
                "net": nf.get("net") or "",
                "from": [nx, ny],
                "to": [round(float(nx) + dx, 3), round(float(ny) + dy, 3)],
            })

    return {
        "schema_version": 1,
        "status": "PASS",
        "delta": [dx, dy],
        "components": comp_moves,
        "wires": wire_moves,
        "netflags": flag_moves,
        "external_wires_to_reroute": external_wires_to_reroute,
    }


# ───────────────────────── 在线 CLI 执行器（--apply） ─────────────────────────

def _apply_layout_live(plan, draw_frames=False):
    payload = json.dumps({"placements": plan["placements"], "frames": plan["frames"] if draw_frames else []})
    js = f"""
const d = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (!d || d.documentType !== {DOC_TYPE_SCH}) return {{ ok: false, error: '当前文档不是原理图页' }};
const plan = {payload};
const comps = (await eda.sch_PrimitiveComponent.getAll()) || [];
const byRef = {{}};
for (const c of comps) {{
  const ct = typeof c.getState_ComponentType === 'function' ? c.getState_ComponentType() : c.componentType;
  if (ct !== 'part') continue;
  const ref = String((typeof c.getState_Designator === 'function' ? c.getState_Designator() : c.designator) || '').trim().toUpperCase();
  const id = typeof c.getState_PrimitiveId === 'function' ? c.getState_PrimitiveId() : c.primitiveId;
  if (ref && id) byRef[ref] = id;
}}
let moved = 0;
const missing = [];
for (const p of plan.placements) {{
  const id = p.id || byRef[String(p.ref || '').toUpperCase()];
  if (!id) {{ missing.push(p.ref); continue; }}
  await eda.sch_PrimitiveComponent.modify(id, {{ x: p.x, y: p.y, rotation: p.rotation || 0 }});
  moved++;
}}
let framesDrawn = 0;
for (const f of plan.frames) {{
  await eda.sch_PrimitiveRectangle.create(f.top_left_xy[0], f.top_left_xy[1], f.width, f.height, 8, 0, f.color || '#2E86C1', 'none', 2, 1, null, null);
  await eda.sch_PrimitiveText.create(f.title_xy[0], f.title_xy[1], f.title, 0, f.color || '#2E86C1', null, 14, true, false, false, 1);
  if (f.subtitle) {{
    await eda.sch_PrimitiveText.create(f.subtitle_xy[0], f.subtitle_xy[1], f.subtitle, 0, '#555555', null, 8, false, false, false, 1);
  }}
  framesDrawn++;
}}
await eda.sch_Document.save();
return {{ ok: true, moved, missing, framesDrawn }};
"""
    return bc.execute(js)


def _apply_routes_live(plan):
    payload = json.dumps({"netflags": plan["netflags"], "wires": plan["wires"]})
    js = f"""
const d = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (!d || d.documentType !== {DOC_TYPE_SCH}) return {{ ok: false, error: '当前文档不是原理图页' }};
const plan = {payload};
let flagCount = 0;
for (const nf of plan.netflags) {{
  await eda.sch_PrimitiveComponent.createNetFlag(nf.flagType, nf.net, nf.x, nf.y, nf.rotation || 0);
  flagCount++;
}}
let wireCount = 0;
for (const w of plan.wires) {{
  if (!w.segments || !w.segments.length) continue;
  if (w.net) {{
    await eda.sch_PrimitiveWire.create(w.segments, w.net);
  }} else {{
    await eda.sch_PrimitiveWire.create(w.segments);
  }}
  wireCount++;
}}
await eda.sch_Document.save();
return {{ ok: true, flagCount, wireCount }};
"""
    return bc.execute(js)


def _apply_cluster_move_live(plan):
    payload = json.dumps(plan)
    js = f"""
const d = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (!d || d.documentType !== {DOC_TYPE_SCH}) return {{ ok: false, error: '当前文档不是原理图页' }};
const plan = {payload};
let movedComps = 0, movedWires = 0, movedFlags = 0;
for (const c of plan.components) {{
  if (!c.id) continue;
  await eda.sch_PrimitiveComponent.modify(c.id, {{ x: c.to[0], y: c.to[1] }});
  movedComps++;
}}
const allWires = (await eda.sch_PrimitiveWire.getAll()) || [];
const wById = {{}};
for (const w of allWires) {{
  const id = typeof w.getState_PrimitiveId === 'function' ? w.getState_PrimitiveId() : w.primitiveId;
  if (id) wById[String(id)] = w;
}}
for (const wm of plan.wires) {{
  const w = wById[String(wm.id)];
  if (!w || typeof w.toAsync !== 'function') continue;
  w.toAsync();
  w.setState_Line(wm.new_segments);
  if (wm.net) w.setState_Net(wm.net);
  await w.done();
  movedWires++;
}}
const allComps = (await eda.sch_PrimitiveComponent.getAll()) || [];
const fById = {{}};
for (const c of allComps) {{
  const id = typeof c.getState_PrimitiveId === 'function' ? c.getState_PrimitiveId() : c.primitiveId;
  if (id) fById[String(id)] = c;
}}
for (const fm of plan.netflags) {{
  const f = fById[String(fm.id)];
  if (!f || typeof f.toAsync !== 'function') continue;
  f.toAsync();
  f.setState_X(fm.to[0]);
  f.setState_Y(fm.to[1]);
  await f.done();
  movedFlags++;
}}
await eda.sch_Document.save();
return {{ ok: true, movedComps, movedWires, movedFlags }};
"""
    return bc.execute(js)


# ───────────────────────── CLI 入口 ─────────────────────────

def main(argv=None):
    _utf8()
    ap = argparse.ArgumentParser(description="原理图确定性排版、真实引脚连线、预期网表对账与整簇移位引擎")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_rp = sub.add_parser("read-pins", help="经内置 CLI 回读当前原理图页真实 BBox 与引脚坐标/朝向")
    p_rp.add_argument("--out", required=True, help="输出 sch_pins.json 路径")
    p_rp.add_argument("--overwrite", action="store_true")

    p_pl = sub.add_parser("plan-layout", help="按模块化声明意图生成零重叠原理图布局计划")
    p_pl.add_argument("--intent", required=True, help="模块布局意图 JSON")
    p_pl.add_argument("--pins", help="可选：read-pins 导出的真实 BBox 快照 JSON")
    p_pl.add_argument("--json-out", help="布局计划 JSON 输出路径")
    p_pl.add_argument("--draw-frames", action="store_true", help="配合 --apply 绘制分色虚线模块框与标题")
    p_pl.add_argument("--apply", action="store_true", help="将布局写入当前激活原理图页并保存")
    p_pl.add_argument("--overwrite", action="store_true")

    p_rc = sub.add_parser("route-connections", help="按真实引脚坐标确定性生成正交避障连线/标签/电源地旗")
    p_rc.add_argument("--pins", help="read-pins 导出的快照 JSON（不传则用 --live 现场回读）")
    p_rc.add_argument("--live", action="store_true", help="直接经内置 CLI 现场回读当前页引脚")
    p_rc.add_argument("--expected", help="本批精确网表 {网名:[位号.脚号,...]}，同时避开已知旧线与旗锚点")
    p_rc.add_argument("--connections", required=True, help="连接意图 JSON")
    p_rc.add_argument("--json-out", help="连线计划 JSON 输出路径")
    p_rc.add_argument("--apply", action="store_true", help="将连线与电源地旗写入当前激活原理图页并保存")
    p_rc.add_argument("--overwrite", action="store_true")

    p_vn = sub.add_parser("verify-netlist", help="Golden Netlist 门禁：预期网表 vs 实际网表集合对账")
    p_vn.add_argument("--expected", required=True, help="预期网表 JSON")
    p_vn.add_argument("--actual", help="实际网表 JSON（支持 sch_snapshot.py 或 EDA 原生网表）")
    p_vn.add_argument("--live", action="store_true", help="经内置 CLI 实时拉取当前原理图网表")
    p_vn.add_argument("--json-out", help="对账报告 JSON 输出路径")
    p_vn.add_argument("--overwrite", action="store_true")

    p_mc = sub.add_parser("move-cluster", help="整簇同步平移器件、内部导线与电源地旗")
    p_mc.add_argument("--pins", required=True, help="read-pins 快照 JSON")
    p_mc.add_argument("--refs", required=True, help="逗号分隔的器件位号（如 U2,R3,C4）")
    p_mc.add_argument("--dx", type=float, required=True, help="X 偏移（原理图单位 10mil）")
    p_mc.add_argument("--dy", type=float, required=True, help="Y 偏移（原理图单位 10mil）")
    p_mc.add_argument("--json-out", help="移位计划 JSON 输出路径")
    p_mc.add_argument("--apply", action="store_true", help="写入当前原理图页并保存")
    p_mc.add_argument("--overwrite", action="store_true")

    a = ap.parse_args(argv)
    try:
        if a.cmd == "read-pins":
            raw = bc.execute(READ_PINS_JS.replace("__SCH__", str(DOC_TYPE_SCH)))
            if not isinstance(raw, dict) or raw.get("docType") != DOC_TYPE_SCH:
                raise bc.BridgeError(f"当前文档类型={raw.get('docType') if isinstance(raw, dict) else None}，不是原理图页")
            snap = enrich_pins_snapshot(raw)
            _write_json(a.out, snap, overwrite=a.overwrite)
            pin_cnt = sum(len(c["pins"]) for c in snap["components"])
            print(f"原理图引脚快照已导出：{a.out}｜器件 {len(snap['components'])}｜引脚 {pin_cnt}｜导线 {len(snap['wires'])}")
            return 0

        if a.cmd == "plan-layout":
            intent = _load_json(a.intent)
            snap = _load_json(a.pins) if a.pins else None
            plan = plan_schematic_layout(intent, pins_snapshot=snap)
            if a.json_out:
                _write_json(a.json_out, plan, overwrite=a.overwrite)
            print(f"原理图布局规划｜状态 {plan['status']}｜模块 {len(plan['frames'])}｜器件 {len(plan['placements'])}")
            if plan["status"] != "PASS":
                print(f"  检查项：{json.dumps(plan['checks'], ensure_ascii=False)}")
                return 1
            if a.apply:
                res = _apply_layout_live(plan, draw_frames=a.draw_frames)
                print(f"  已写入 EDA：{json.dumps(res, ensure_ascii=False)}")
            return 0

        if a.cmd == "route-connections":
            if a.live:
                raw = bc.execute(READ_PINS_JS.replace("__SCH__", str(DOC_TYPE_SCH)))
                if not isinstance(raw, dict) or raw.get("docType") != DOC_TYPE_SCH:
                    raise bc.BridgeError("当前文档不是原理图页")
                snap = enrich_pins_snapshot(raw)
            elif a.pins:
                snap = enrich_pins_snapshot(_load_json(a.pins))
            else:
                raise ValueError("必须提供 --pins 或 --live")
            conn_spec = _load_json(a.connections)
            batch = _load_json(a.expected) if a.expected else None
            if a.expected and batch is None:
                raise ValueError("指定的本批预期网表为 null")
            plan = route_schematic_connections(snap, conn_spec, expected=batch)
            if a.json_out:
                _write_json(a.json_out, plan, overwrite=a.overwrite)
            s = plan["summary"]
            print(f"原理图自动连线｜状态 {plan['status']}｜线组 {s['wire_groups']}（{s['segment_count']} 段）｜"
                  f"电源/地旗 {s['netflags']}｜标签 {s['labels']}｜告警 {s['warnings']}｜错误 {s['errors']}")
            for w in plan["warnings"]:
                print(f"  [WARN] {w}")
            for e in plan["errors"]:
                print(f"  [BLOCK] {e}")
            if plan["status"] != "PASS":
                return 1
            if a.apply:
                res = _apply_routes_live(plan)
                print(f"  已写入 EDA：{json.dumps(res, ensure_ascii=False)}")
            return 0

        if a.cmd == "verify-netlist":
            exp = _load_json(a.expected)
            if a.live:
                raw = bc.execute("const nl = await eda.sch_Netlist.getNetlist(); return { netlist: nl };")
                act = raw.get("netlist") if isinstance(raw, dict) else None
                if act is None:
                    raise bc.BridgeError("实时拉取原理图网表失败")
            elif a.actual:
                act = _load_json(a.actual)
            else:
                raise ValueError("必须提供 --actual 或 --live")
            rep = verify_golden_netlist(exp, act)
            if a.json_out:
                _write_json(a.json_out, rep, overwrite=a.overwrite)
            s = rep["summary"]
            print(f"Golden Netlist 对账｜状态 {rep['status']}｜预期网 {s['expected_nets']}｜实际网 {s['actual_nets']}｜"
                  f"BLOCK {s['block_count']}｜WARN {s['warn_count']}")
            for f in rep["findings"]:
                print(f"  [{f['severity']}] {f['code']} ({f['net']}): {f['detail']}")
                print(f"      建议：{f['suggested_action']}")
            return 0 if rep["status"] == "PASS" else 1

        if a.cmd == "move-cluster":
            snap = _load_json(a.pins)
            refs = [r.strip() for r in a.refs.split(",") if r.strip()]
            plan = plan_move_cluster(snap, refs, a.dx, a.dy)
            if a.json_out:
                _write_json(a.json_out, plan, overwrite=a.overwrite)
            print(f"整簇平移规划｜位移 ({plan['delta'][0]}, {plan['delta'][1]})｜"
                  f"器件 {len(plan['components'])}｜内部导线 {len(plan['wires'])}｜电源/地旗 {len(plan['netflags'])}｜"
                  f"需重连外部导线 {len(plan['external_wires_to_reroute'])}")
            if a.apply:
                res = _apply_cluster_move_live(plan)
                print(f"  已写入 EDA：{json.dumps(res, ensure_ascii=False)}")
            return 0

    except (bc.BridgeError, ValueError, KeyError, TypeError, OSError, IndexError, AttributeError, ArithmeticError) as e:
        msg = str(e)
        print(msg if msg.startswith("BLOCKED:") else f"BLOCKED: {msg}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
