#!/usr/bin/env python3
"""原理图美观性与可读性轻量守卫（零前置 spec 文件，纯标准库，离线 / 内置 CLI 只读）。

无需手写重型 schematic-project.json，直接读取当前原理图页（或离线 JSON）快速检出常见版面丑病与误读隐患：
  BLOCK（退出码 1，硬可读性缺陷）：
    - SCH.AESTH.NON_ORTHOGONAL_WIRE  非正交斜线（偏离水平/垂直超过阈值）
    - SCH.AESTH.FOUR_WAY_JUNCTION    同网四线十字交叉节点（易与跨线混淆，须改错开 T 接）
    - SCH.AESTH.WIRE_THROUGH_BODY    导线直接穿过器件本体内核区
    - SCH.AESTH.COMP_OVERLAP         两个器件本体包围盒重叠
    - SCH.AESTH.OUT_OF_SHEET         器件或文本超出页框范围
    - SCH.AESTH.FRAME_OVERLAP        两个同级功能模块框重叠（排除合法嵌套子框）
    - SCH.AESTH.EMPTY_OR_ORPHAN_NETLABEL 空网络标签/空网络旗或未接任何导线的悬空孤立网络标签
  WARN（退出码 0，审美与排版整理提示）：
    - SCH.AESTH.NETFLAG_ORIENTATION  电源/GND 符号偏离标准正向（如横插、倒插）
    - SCH.AESTH.NETFLAG_OVERLAP      电源/GND 符号互相重叠或压在器件本体上
    - SCH.AESTH.TEXT_ROTATION        文本/标注旋转角非 0°/90°（倒置或斜字）
    - SCH.AESTH.TEXT_OVERLAP         文本互相压字或压在器件本体上
    - SCH.AESTH.WIRE_OVER_TEXT       导线穿过文本区域压字
    - SCH.AESTH.ZIGZAG_STAIR         极短碎折线段（多余小台阶/抖动走线）
    - SCH.AESTH.DENSITY_HIGH         器件面积占页框比例超过建议上限
    - SCH.AESTH.FRAME_CUTS_PART      器件本体跨压在功能模块边框线上
    - SCH.AESTH.FRAME_GAP_NARROW     相邻功能模块框间空白隔离通道过窄
    - SCH.AESTH.MISSING_MODULE_FRAMES 多器件页缺少按电路类型区分的功能模块框
    - SCH.AESTH.ATTR_ORIENTATION     元器件位号/参数值朝向非统一 0° 水平正向
    - SCH.AESTH.ATTR_OVERLAP         元器件位号/参数值互压、压器件本体、压导线、压文本、压网络旗或跨模块框边
    - SCH.AESTH.NETLABEL_ORIENTATION 网络标签/电源地符号文字朝向非统一 0° 水平正向
    - SCH.AESTH.CONNECTOR_UNLABELED  对外/调试/传感器连接器缺少规范接口引脚定义标注

所有阈值全部来自 data/design-rules.json（schematic.aesthetics 与 page_occupancy_suggest_at），零裸阈值。
退出码：0 声明范围内无阻断（允许 WARN）；1 检出硬缺陷（BLOCK）；2 输入非法或 CLI 通道异常（BLOCKED）。
"""
import argparse
import base64
import io
import json
import math
import re
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RULES_PATH = ROOT / "data" / "design-rules.json"
sys.path.insert(0, str(HERE))
import cli_client as bc  # noqa: E402  # 纯内置 CLI 通道

DOC_TYPE_SCH = 1

LIVE_SCH_JS = r"""
const d = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (!d || d.documentType !== __SCH__) { return { docType: d ? d.documentType : null }; }
const rd = (obj, fn, prop, defv) => {
  if (obj && typeof obj[fn] === 'function') {
    const v = obj[fn]();
    if (v !== undefined && v !== null) return v;
  }
  return (obj && obj[prop] !== undefined && obj[prop] !== null) ? obj[prop] : defv;
};
const numOrNull = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const all = await eda.sch_PrimitiveComponent.getAll();
if (!Array.isArray(all)) throw Error("器件采集失败");
const parts = [];
const netflags = [];
let sheet_bbox = null;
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
    let bbox = null;
    try {
      const b = await eda.sch_Primitive.getPrimitivesBBox([pid]);
      if (b && typeof b.minX === 'number') bbox = [b.minX, b.minY, b.maxX, b.maxY];
    } catch (e) {}
    netflags.push({
      id: String(pid || ('flag_' + netflags.length)),
      name: String(rd(c, 'getState_Name', 'name', '') || ''),
      net: String(rd(c, 'getState_Net', 'net', '') || ''),
      x: numOrNull(rd(c, 'getState_X', 'x', null)),
      y: numOrNull(rd(c, 'getState_Y', 'y', null)),
      rotation: numOrNull(rd(c, 'getState_Rotation', 'rotation', 0)) || 0,
      bbox
    });
    continue;
  }
  if (ctype === 'part') {
    let bbox = null;
    try {
      const b = await eda.sch_Primitive.getPrimitivesBBox([pid]);
      if (b && typeof b.minX === 'number') bbox = [b.minX, b.minY, b.maxX, b.maxY];
    } catch (e) {}
    parts.push({
      id: String(pid || ('part_' + parts.length)),
      ref: String(rd(c, 'getState_Designator', 'designator', '') || ''),
      x: numOrNull(rd(c, 'getState_X', 'x', null)),
      y: numOrNull(rd(c, 'getState_Y', 'y', null)),
      rotation: numOrNull(rd(c, 'getState_Rotation', 'rotation', 0)) || 0,
      bbox
    });
  }
}
const texts = [];
const rawTexts = await eda.sch_PrimitiveText.getAll();
if (!Array.isArray(rawTexts)) throw Error("文本采集失败");
for (const t of rawTexts) {
  const tid = rd(t, 'getState_PrimitiveId', 'primitiveId', null);
  let bbox = null;
  try {
    const b = await eda.sch_Primitive.getPrimitivesBBox([tid]);
    if (b && typeof b.minX === 'number') bbox = [b.minX, b.minY, b.maxX, b.maxY];
  } catch (e) {}
  texts.push({
    id: String(tid || ('txt_' + texts.length)),
    content: String(rd(t, 'getState_Content', 'content', '') || ''),
    rotation: numOrNull(rd(t, 'getState_Rotation', 'rotation', 0)) || 0,
    bbox
  });
}
const wires = [];
const rawWires = await eda.sch_PrimitiveWire.getAll();
if (!Array.isArray(rawWires)) throw Error("导线采集失败");
for (const w of rawWires) {
  const wline = rd(w, 'getState_Line', 'line', null);
  if (!Array.isArray(wline) || wline.length < 4) continue;
  // 嘉立创EDA 4.1.128 实测：sch_PrimitiveWire.line 为独立 4 元线段序列 [x1,y1,x2,y2, x3,y3,x4,y4,...]
  const segments = [];
  if (wline.length % 4 === 0) {
    for (let i = 0; i + 3 < wline.length; i += 4) {
      segments.push([wline[i], wline[i + 1], wline[i + 2], wline[i + 3]]);
    }
  } else {
    for (let i = 0; i + 3 < wline.length; i += 2) {
      segments.push([wline[i], wline[i + 1], wline[i + 2], wline[i + 3]]);
    }
  }
  wires.push({
    id: String(rd(w, 'getState_PrimitiveId', 'primitiveId', null) || ('w_' + wires.length)),
    net: String(rd(w, 'getState_Net', 'net', '') || ''),
    segments
  });
}
const rects = [];
if (eda.sch_PrimitiveRectangle && typeof eda.sch_PrimitiveRectangle.getAll === 'function') {
  const rawRects = (await eda.sch_PrimitiveRectangle.getAll()) || [];
  for (const r of rawRects) {
    const rid = rd(r, 'getState_PrimitiveId', 'primitiveId', null);
    let bbox = null;
    try {
      const b = await eda.sch_Primitive.getPrimitivesBBox([rid]);
      if (b && typeof b.minX === 'number') bbox = [b.minX, b.minY, b.maxX, b.maxY];
    } catch (e) {}
    if (!bbox) {
      const rx = numOrNull(rd(r, 'getState_TopLeftX', 'topLeftX', null));
      const ry = numOrNull(rd(r, 'getState_TopLeftY', 'topLeftY', null));
      const rw = numOrNull(rd(r, 'getState_Width', 'width', null));
      const rh = numOrNull(rd(r, 'getState_Height', 'height', null));
      if (rx !== null && ry !== null && rw !== null && rh !== null) {
        bbox = [rx, ry - rh, rx + rw, ry];
      }
    }
    rects.push({
      id: String(rid || ('rect_' + rects.length)),
      lineType: rd(r, 'getState_LineType', 'lineType', null),
      color: rd(r, 'getState_Color', 'color', null),
      bbox
    });
  }
}
const partRefById = {};
for (const p of parts) { partRefById[p.id] = p.ref || p.id; }
const nfIdSet = new Set(netflags.map(n => n.id));
const wireIdSet = new Set(wires.map(w => w.id));
const comp_attrs = [];
const net_attrs = [];
if (eda.sch_PrimitiveAttribute && typeof eda.sch_PrimitiveAttribute.getAll === 'function') {
  const rawAttrs = (await eda.sch_PrimitiveAttribute.getAll()) || [];
  for (const a of rawAttrs) {
    const pid = String(rd(a, 'getState_ParentPrimitiveId', 'parentPrimitiveId', '') || '');
    if (!pid) continue;
    const vVis = !!rd(a, 'getState_ValueVisible', 'valueVisible', false);
    const kVis = !!rd(a, 'getState_KeyVisible', 'keyVisible', false);
    if (!vVis && !kVis) continue;
    const aid = rd(a, 'getState_PrimitiveId', 'primitiveId', null);
    const aKey = String(rd(a, 'getState_Key', 'key', '') || '');
    const aVal = String(rd(a, 'getState_Value', 'value', '') || '');
    const aRot = numOrNull(rd(a, 'getState_Rotation', 'rotation', 0)) || 0;
    if (pid in partRefById) {
      let bbox = null;
      try {
        const b = await eda.sch_Primitive.getPrimitivesBBox([aid]);
        if (b && typeof b.minX === 'number' && (b.maxX - b.minX) > 0 && (b.maxY - b.minY) > 0) {
          bbox = [b.minX, b.minY, b.maxX, b.maxY];
        }
      } catch (e) {}
      if (!bbox) continue;
      comp_attrs.push({
        id: String(aid || ('attr_' + comp_attrs.length)),
        ref: partRefById[pid],
        key: aKey,
        val: aVal,
        rotation: aRot,
        bbox
      });
    } else if ((nfIdSet.has(pid) || wireIdSet.has(pid)) && aVal) {
      net_attrs.push({
        id: String(aid || ('nattr_' + net_attrs.length)),
        kind: nfIdSet.has(pid) ? 'netflag' : 'wire',
        key: aKey,
        val: aVal,
        rotation: aRot
      });
    }
  }
}
let doc_zip_b64 = null;
try {
  if (eda.sys_FileManager && typeof eda.sys_FileManager.getDocumentFile === 'function') {
    const f = await eda.sys_FileManager.getDocumentFile();
    if (f && typeof f.arrayBuffer === 'function') {
      const buf = new Uint8Array(await f.arrayBuffer());
      let s = '';
      const chunk = 0x8000;
      for (let i = 0; i < buf.length; i += chunk) {
        s += String.fromCharCode.apply(null, buf.subarray(i, i + chunk));
      }
      doc_zip_b64 = btoa(s);
    }
  }
} catch (e) {}
return {
  docType: d.documentType,
  source: 'live',
  page_uuid: d.uuid,
  info_only_verified: all.length === 1 && sheet_bbox !== null && rawWires.length === 0,
  page: String(d.name || d.uuid || 'page-1'),
  unit: 'sch_api_10mil',
  sheet_bbox,
  components: parts,
  netflags,
  texts,
  wires,
  rects,
  comp_attrs,
  net_attrs,
  doc_zip_b64
};
"""


def load_aesthetics_rules():
    data = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    sch = data.get("schematic")
    if not isinstance(sch, dict) or not isinstance(sch.get("aesthetics"), dict):
        raise ValueError("data/design-rules.json 缺少 schematic.aesthetics 配置")
    cfg = dict(sch["aesthetics"])
    cfg["page_occupancy_suggest_at"] = sch.get("page_occupancy_suggest_at")
    required = (
        "ortho_tol_deg",
        "endpoint_snap_tol_units",
        "min_wire_len_units",
        "min_jog_len_units",
        "body_inset_ratio",
        "min_overlap_units",
        "allowed_netflag_rotations_deg",
        "allowed_text_rotations_deg",
        "allowed_attr_rotations_deg",
        "connector_ref_prefixes",
        "min_frame_dim_units",
        "min_frame_gap_units",
        "min_parts_for_frame_warn",
        "page_occupancy_suggest_at",
    )
    missing = [k for k in required if cfg.get(k) is None]
    if missing:
        raise ValueError(f"data/design-rules.json 的 schematic.aesthetics 缺少字段：{missing}")
    return cfg


def _is_num(v):
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v)


def _norm_bbox(bb, label):
    if bb is None:
        return None
    if not isinstance(bb, (list, tuple)) or len(bb) != 4 or not all(_is_num(v) for v in bb):
        raise ValueError(f"{label} 的 bbox 必须为 4 个有限数 [minX,minY,maxX,maxY]")
    x0, y0, x1, y1 = (float(v) for v in bb)
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def _shrink_bbox(bb, ratio):
    x0, y0, x1, y1 = bb
    dx = (x1 - x0) * ratio
    dy = (y1 - y0) * ratio
    if x1 - x0 <= 2 * dx or y1 - y0 <= 2 * dy:
        return None
    return (x0 + dx, y0 + dy, x1 - dx, y1 - dy)


def _bbox_overlap_size(a, b):
    ox = min(a[2], b[2]) - max(a[0], b[0])
    oy = min(a[3], b[3]) - max(a[1], b[1])
    if ox <= 0.0 or oy <= 0.0:
        return 0.0
    return min(ox, oy)


def _seg_intersects_bbox(p1, p2, bb):
    """Liang-Barsky 线段与闭合矩形相交判定（含线段穿过内部或部分落在内部）。"""
    x1, y1 = p1
    x2, y2 = p2
    dx, dy = x2 - x1, y2 - y1
    t0, t1 = 0.0, 1.0
    for p, q in (
        (-dx, x1 - bb[0]),
        (dx, bb[2] - x1),
        (-dy, y1 - bb[1]),
        (dy, bb[3] - y1),
    ):
        if p == 0.0:
            if q < 0.0:
                return False
        else:
            t = q / p
            if p < 0.0:
                if t > t1:
                    return False
                if t > t0:
                    t0 = t
            else:
                if t < t0:
                    return False
                if t < t1:
                    t1 = t
    return t0 <= t1


def _wire_segments(w, idx):
    """把 wire 拆为 [(x1,y1),(x2,y2)] 线段列表。
    支持：
      - segments: [[x1,y1,x2,y2], ...]（EDA 4.1.128 独立线段序列，无伪跳线）
      - line: [x1,y1,x2,y2,...]（自动兼容连续折线；若带 format='eda_segments' 则按 4 元分段）
      - segment: [x1,y1,x2,y2]（单段）
    """
    if not isinstance(w, dict):
        raise ValueError(f"wires[{idx}] 不是对象")
    if isinstance(w.get("segments"), list):
        out = []
        for si, s in enumerate(w["segments"]):
            if not isinstance(s, list) or len(s) != 4 or not all(_is_num(v) for v in s):
                raise ValueError(f"wires[{idx}].segments[{si}] 必须为 4 个有限数")
            out.append(((float(s[0]), float(s[1])), (float(s[2]), float(s[3]))))
        return out
    pts = []
    if isinstance(w.get("line"), list):
        raw = w["line"]
        if len(raw) < 4 or len(raw) % 2 != 0 or not all(_is_num(v) for v in raw):
            raise ValueError(f"wires[{idx}].line 必须为偶数个有限坐标且至少 2 个点")
        if w.get("format") == "eda_segments" and len(raw) % 4 == 0:
            return [((float(raw[i]), float(raw[i + 1])), (float(raw[i + 2]), float(raw[i + 3])))
                    for i in range(0, len(raw), 4)]
        for i in range(0, len(raw), 2):
            pts.append((float(raw[i]), float(raw[i + 1])))
    elif isinstance(w.get("segment"), list):
        seg = w["segment"]
        if len(seg) != 4 or not all(_is_num(v) for v in seg):
            raise ValueError(f"wires[{idx}].segment 必须为 4 个有限数")
        pts = [(float(seg[0]), float(seg[1])), (float(seg[2]), float(seg[3]))]
    else:
        raise ValueError(f"wires[{idx}] 缺少 segments / line / segment 坐标")
    return [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]


def _is_downward_netflag(name):
    """判定应当垂直朝下的电源/地符号：各类地网（GND/VSS/PE）以及负电源轨（-5V/-12V/VEE/VNEG 等）。"""
    u = str(name or "").strip().upper()
    if not u:
        return False
    if u in ("GND", "AGND", "PGND", "DGND", "VSS", "GNDA", "GNDD", "EARTH", "PE", "VEE", "AVEE", "DVEE", "VNEG"):
        return True
    if "GND" in u or "VSS" in u or "VEE" in u:
        return True
    if u.startswith("-") and any(ch.isdigit() for ch in u):
        return True
    return False


def _is_gnd_name(name):
    return _is_downward_netflag(name)


def _flag_direction_from_bbox(x, y, bb):
    """按 EasyEDA 原理图 Y 轴向上坐标系，从锚点 (x,y) 到 BBox 中心向量判定符号真实物理朝向。"""
    cx = (bb[0] + bb[2]) / 2
    cy = (bb[1] + bb[3]) / 2
    dx, dy = cx - x, cy - y
    if abs(dy) > abs(dx):
        return "up" if dy > 0.0 else "down"
    if abs(dx) > 0.0:
        return "right" if dx > 0.0 else "left"
    return None


def _norm_deg(rot):
    if not _is_num(rot):
        return 0
    return int(round(float(rot))) % 360


def audit_aesthetics(data, cfg=None):
    """执行原理图版面美观性与可读性确定性审查。"""
    if not isinstance(data, dict):
        raise ValueError("输入必须为 JSON 对象")
    cfg = cfg or load_aesthetics_rules()
    ortho_tol = float(cfg["ortho_tol_deg"])
    snap_tol = float(cfg["endpoint_snap_tol_units"])
    min_len = float(cfg["min_wire_len_units"])
    min_jog = float(cfg["min_jog_len_units"])
    inset_ratio = float(cfg["body_inset_ratio"])
    min_ov = float(cfg["min_overlap_units"])
    allowed_nf = {int(x) % 360 for x in cfg["allowed_netflag_rotations_deg"]}
    allowed_txt = {int(x) % 360 for x in cfg["allowed_text_rotations_deg"]}
    allowed_attr = {int(x) % 360 for x in cfg["allowed_attr_rotations_deg"]}
    conn_prefixes = [str(x).upper() for x in (cfg["connector_ref_prefixes"] or []) if str(x).strip()]
    min_frame_dim = float(cfg["min_frame_dim_units"])
    min_frame_gap = float(cfg["min_frame_gap_units"])
    min_parts_for_frame = int(cfg["min_parts_for_frame_warn"])
    occ_limit = float(cfg["page_occupancy_suggest_at"])

    sheet = _norm_bbox(data.get("sheet_bbox"), "sheet_bbox")
    comps_in = data.get("components") or []
    flags_in = data.get("netflags") or []
    texts_in = data.get("texts") or []
    wires_in = data.get("wires") or []
    if not all(isinstance(x, list) for x in (comps_in, flags_in, texts_in, wires_in)):
        raise ValueError("components / netflags / texts / wires 必须为数组")

    issues = []

    def add(severity, code, detail, **extra):
        rec = {"severity": severity, "code": code, "detail": detail}
        rec.update(extra)
        issues.append(rec)

    # 1) 器件 BBox 归一化、互重叠与出框检查
    comps = []
    comp_area_sum = 0.0
    for idx, c in enumerate(comps_in):
        if not isinstance(c, dict):
            raise ValueError(f"components[{idx}] 不是对象")
        ref = str(c.get("ref") or c.get("id") or f"C_{idx}")
        bb = _norm_bbox(c.get("bbox"), f"components[{idx}] ({ref})")
        comps.append((ref, bb))
        if bb is not None:
            comp_area_sum += (bb[2] - bb[0]) * (bb[3] - bb[1])
            if sheet is not None:
                if bb[0] < sheet[0] or bb[1] < sheet[1] or bb[2] > sheet[2] or bb[3] > sheet[3]:
                    add("BLOCK", "SCH.AESTH.OUT_OF_SHEET", f"器件 {ref} 超出页框范围", ref=ref, bbox=list(bb))

    for i in range(len(comps)):
        ref1, b1 = comps[i]
        if b1 is None:
            continue
        for j in range(i + 1, len(comps)):
            ref2, b2 = comps[j]
            if b2 is None:
                continue
            ov = _bbox_overlap_size(b1, b2)
            if ov >= min_ov:
                add("BLOCK", "SCH.AESTH.COMP_OVERLAP",
                    f"器件 {ref1} 与 {ref2} 包围盒重叠（最小重叠深度 {ov:.2f} 单位）",
                    refs=[ref1, ref2])

    # 2) 页面器件占空比提醒（软建议）
    occupancy = None
    if sheet is not None:
        s_area = (sheet[2] - sheet[0]) * (sheet[3] - sheet[1])
        if s_area > 0.0:
            occupancy = comp_area_sum / s_area
            if occupancy > occ_limit:
                add("WARN", "SCH.AESTH.DENSITY_HIGH",
                    f"器件占空比 {occupancy * 100:.1f}% 超过建议上限 {occ_limit * 100:.0f}%，建议扩大图框或功能分页")

    # 3) 电源/GND 符号朝向与互重叠检查（优先用实测 BBox 相对锚点物理朝向：正电源朝上、GND 朝下）
    flag_boxes = []
    for idx, nf in enumerate(flags_in):
        if not isinstance(nf, dict):
            raise ValueError(f"netflags[{idx}] 不是对象")
        nm = str(nf.get("net") or nf.get("name") or nf.get("id") or f"flag_{idx}")
        fid = str(nf.get("id") or f"flag_{idx}")
        bb = _norm_bbox(nf.get("bbox"), f"netflags[{idx}] ({nm})")
        fx, fy = nf.get("x"), nf.get("y")
        rot = _norm_deg(nf.get("rotation", 0))
        flag_boxes.append((fid, nm, bb))
        if bb is not None and _is_num(fx) and _is_num(fy):
            phys = _flag_direction_from_bbox(float(fx), float(fy), bb)
            want = "down" if _is_downward_netflag(nm) else "up"
            if phys and phys != want:
                add("WARN", "SCH.AESTH.NETFLAG_ORIENTATION",
                    f"电源/地符号 {nm} 实际物理朝向为 {phys}（rot={rot}°），建议{'朝下' if want == 'down' else '朝上'}",
                    net=nm, direction=phys, expected=want, rotation=rot, x=fx, y=fy)
        elif rot not in allowed_nf:
            add("WARN", "SCH.AESTH.NETFLAG_ORIENTATION",
                f"电源/地符号 {nm} 旋转角为 {rot}°（建议正向 {sorted(allowed_nf)}°：电源朝上、GND 朝下）",
                net=nm, rotation=rot, x=fx, y=fy)

    for i in range(len(flag_boxes)):
        f1, n1, b1 = flag_boxes[i]
        if b1 is None:
            continue
        for j in range(i + 1, len(flag_boxes)):
            f2, n2, b2 = flag_boxes[j]
            if b2 is None:
                continue
            ov = _bbox_overlap_size(b1, b2)
            if ov >= min_ov:
                add("WARN", "SCH.AESTH.NETFLAG_OVERLAP",
                    f"电源/地符号 {n1} 与 {n2} 包围盒重叠（最小重叠深度 {ov:.2f} 单位），建议错开短线拉开净距",
                    ids=[f1, f2], nets=[n1, n2])
        for ref, cb in comps:
            if cb is None:
                continue
            inner = _shrink_bbox(cb, inset_ratio)
            if inner is not None and _bbox_overlap_size(b1, inner) >= min_ov:
                add("WARN", "SCH.AESTH.NETFLAG_OVERLAP",
                    f"电源/地符号 {n1} 压在器件 {ref} 本体内部",
                    id=f1, net=n1, ref=ref)

    # 4) 文本旋转、出框、文本互压、文本压器件检查
    texts = []
    for idx, t in enumerate(texts_in):
        if not isinstance(t, dict):
            raise ValueError(f"texts[{idx}] 不是对象")
        tid = str(t.get("id") or f"T_{idx}")
        txt = str(t.get("content") or "").strip()
        rot = _norm_deg(t.get("rotation", 0))
        bb = _norm_bbox(t.get("bbox"), f"texts[{idx}] ({tid})")
        texts.append((tid, txt, bb))
        if rot not in allowed_txt:
            add("WARN", "SCH.AESTH.TEXT_ROTATION",
                f"文本 {txt or tid!r} 旋转角为 {rot}°（建议仅使用 {sorted(allowed_txt)}° 正向阅读）",
                id=tid, rotation=rot)
        if bb is not None and sheet is not None:
            if bb[0] < sheet[0] or bb[1] < sheet[1] or bb[2] > sheet[2] or bb[3] > sheet[3]:
                add("BLOCK", "SCH.AESTH.OUT_OF_SHEET", f"文本 {txt or tid!r} 超出页框范围", id=tid, bbox=list(bb))

    for i in range(len(texts)):
        t1, txt1, b1 = texts[i]
        if b1 is None:
            continue
        for j in range(i + 1, len(texts)):
            t2, txt2, b2 = texts[j]
            if b2 is None:
                continue
            ov = _bbox_overlap_size(b1, b2)
            if ov >= min_ov:
                add("WARN", "SCH.AESTH.TEXT_OVERLAP",
                    f"文本 {txt1 or t1!r} 与 {txt2 or t2!r} 重叠压字",
                    ids=[t1, t2])
        for ref, cb in comps:
            if cb is None:
                continue
            inner = _shrink_bbox(cb, inset_ratio)
            if inner is not None and _bbox_overlap_size(b1, inner) >= min_ov:
                add("WARN", "SCH.AESTH.TEXT_OVERLAP",
                    f"文本 {txt1 or t1!r} 压在器件 {ref} 本体内部",
                    id=t1, ref=ref)

    # 5) 导线正交性、极短碎折线、穿器件本体、压文本与四线十字结检查
    comp_cores = [(ref, bb, _shrink_bbox(bb, inset_ratio)) for ref, bb in comps if bb is not None]
    comp_cores = [(ref, bb, core) for ref, bb, core in comp_cores if core is not None]

    def _pt_inside(pt, box, tol=0.0):
        return (box[0] + tol <= pt[0] <= box[2] - tol) and (box[1] + tol <= pt[1] <= box[3] - tol)

    def _pt_on_or_outside(pt, box, tol):
        return not _pt_inside(pt, box, tol)

    # 按 net 聚合同网节点检测四线十字交叉结；无名导线（net==""）仅按端点重合检测，避免不同无名网合法跨线被误报为十字结
    net_segs = defaultdict(list)
    seg_total = 0
    for idx, w in enumerate(wires_in):
        wid = str(w.get("id") or f"W_{idx}")
        net = str(w.get("net") or "").strip()
        segs = _wire_segments(w, idx)
        for si, (p1, p2) in enumerate(segs):
            seg_len = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            if seg_len < min_len:
                continue
            seg_total += 1
            sid = f"{wid}#{si}"
            net_segs[net].append((sid, p1, p2))

            # 5a) 非正交斜线检测
            dx, dy = abs(p2[0] - p1[0]), abs(p2[1] - p1[1])
            ang_from_axis = math.degrees(math.atan2(min(dx, dy), max(dx, dy)))
            if ang_from_axis > ortho_tol:
                add("BLOCK", "SCH.AESTH.NON_ORTHOGONAL_WIRE",
                    f"导线 {sid}（网络 {net or '无名'}）非正交斜线：偏离水平/垂直 {ang_from_axis:.1f}°",
                    id=sid, net=net, segment=[p1[0], p1[1], p2[0], p2[1]])

            # 5b) 极短碎折线检测（折线内部短台阶）
            if len(segs) >= 2 and seg_len < min_jog:
                add("WARN", "SCH.AESTH.ZIGZAG_STAIR",
                    f"导线 {sid}（网络 {net or '无名'}）存在极短碎折段（长 {seg_len:.2f} < {min_jog} 单位），建议拉直对齐",
                    id=sid, net=net, length=round(seg_len, 2))

            # 5c) 导线穿过器件本体内核区（排除仅停在器件引脚外缘、未深入内核的正常接入段）
            for ref, full_bb, core in comp_cores:
                if _seg_intersects_bbox(p1, p2, core):
                    # 若某端点严格停在内核边缘（引脚接触区）而未穿越内核内部，放行；否则判穿本体
                    p1_in_core = _pt_inside(p1, core, snap_tol)
                    p2_in_core = _pt_inside(p2, core, snap_tol)
                    p1_out_full = _pt_on_or_outside(p1, full_bb, snap_tol)
                    p2_out_full = _pt_on_or_outside(p2, full_bb, snap_tol)
                    # 两端都在外框外侧（完全横穿）或任一端点落入内核深处 → 确认为导线穿器件本体
                    if (p1_out_full and p2_out_full) or p1_in_core or p2_in_core:
                        add("BLOCK", "SCH.AESTH.WIRE_THROUGH_BODY",
                            f"导线 {sid}（网络 {net or '无名'}）直接穿过器件 {ref} 本体内部",
                            id=sid, net=net, ref=ref)

            # 5d) 导线压文本
            for tid, txt, tb in texts:
                if tb is not None and _seg_intersects_bbox(p1, p2, tb):
                    add("WARN", "SCH.AESTH.WIRE_OVER_TEXT",
                        f"导线 {sid}（网络 {net or '无名'}）穿过文本 {txt or tid!r} 压字",
                        id=sid, text_id=tid)

    # 5e) 四线十字交叉节点（同网在同一点发出 >=4 条方向不同的线段）
    for net, segs in sorted(net_segs.items()):
        nodes = []
        adj = defaultdict(list)

        def get_node(pt):
            for ni, (nx, ny) in enumerate(nodes):
                if math.hypot(pt[0] - nx, pt[1] - ny) <= snap_tol:
                    return ni
            nodes.append(pt)
            return len(nodes) - 1

        # 仅对有显式网名的同网导线按中段十字相交拆点（无名导线 net=="" 可能是两条不同网络合法跨线，仅按端点重合判定）
        split_pts = defaultdict(list)
        if net:
            for i in range(len(segs)):
                _, a1, a2 = segs[i]
                for j in range(i + 1, len(segs)):
                    _, b1, b2 = segs[j]
                    # 仅判正交十字交叉（一条水平、一条垂直）
                    a_h = abs(a1[1] - a2[1]) <= snap_tol
                    a_v = abs(a1[0] - a2[0]) <= snap_tol
                    b_h = abs(b1[1] - b2[1]) <= snap_tol
                    b_v = abs(b1[0] - b2[0]) <= snap_tol
                    if a_h and b_v:
                        ix, iy = b1[0], a1[1]
                        if (min(a1[0], a2[0]) + snap_tol < ix < max(a1[0], a2[0]) - snap_tol
                                and min(b1[1], b2[1]) + snap_tol < iy < max(b1[1], b2[1]) - snap_tol):
                            split_pts[i].append((ix, iy))
                            split_pts[j].append((ix, iy))
                    elif a_v and b_h:
                        ix, iy = a1[0], b1[1]
                        if (min(b1[0], b2[0]) + snap_tol < ix < max(b1[0], b2[0]) - snap_tol
                                and min(a1[1], a2[1]) + snap_tol < iy < max(a1[1], a2[1]) - snap_tol):
                            split_pts[i].append((ix, iy))
                            split_pts[j].append((ix, iy))

        for i, (sid, p1, p2) in enumerate(segs):
            mids = split_pts.get(i)
            if not mids:
                u, v = get_node(p1), get_node(p2)
                if u != v:
                    adj[u].append((sid, p2[0] - p1[0], p2[1] - p1[1]))
                    adj[v].append((sid, p1[0] - p2[0], p1[1] - p2[1]))
            else:
                chain = [p1] + sorted(mids, key=lambda q: math.hypot(q[0] - p1[0], q[1] - p1[1])) + [p2]
                for k in range(len(chain) - 1):
                    q1, q2 = chain[k], chain[k + 1]
                    if math.hypot(q2[0] - q1[0], q2[1] - q1[1]) < min_len:
                        continue
                    u, v = get_node(q1), get_node(q2)
                    if u != v:
                        adj[u].append((sid, q2[0] - q1[0], q2[1] - q1[1]))
                        adj[v].append((sid, q1[0] - q2[0], q1[1] - q2[1]))

        for ni, edges in adj.items():
            # 按方向去重（防重叠线段误算为多分支）
            dirs = set()
            for _sid, vx, vy in edges:
                ang = int(round(math.degrees(math.atan2(vy, vx)) / 10)) * 10 % 360
                dirs.add(ang)
            if len(dirs) >= 4:
                nx, ny = nodes[ni]
                add("BLOCK", "SCH.AESTH.FOUR_WAY_JUNCTION",
                    f"网络 {net or '(无名)'} 在 ({nx:.1f},{ny:.1f}) 处存在四线十字交叉结（易与跨线混淆，须改为错开 T 接）",
                    net=net, x=round(nx, 2), y=round(ny, 2), branch_count=len(dirs))

    # 6) 功能模块虚线框分区隔离检查（仅当输入包含 rects 字段时检查缺失；存在模块框时检查互重叠/窄通道/切器件）
    has_rects_field = "rects" in data
    rects_in = data.get("rects") or []
    if not isinstance(rects_in, list):
        raise ValueError("rects 必须为数组")
    frames = []
    for idx, r in enumerate(rects_in):
        if not isinstance(r, dict):
            raise ValueError(f"rects[{idx}] 不是对象")
        rid = str(r.get("id") or f"R_{idx}")
        bb = _norm_bbox(r.get("bbox"), f"rects[{idx}] ({rid})")
        if bb is None:
            continue
        if (bb[2] - bb[0]) >= min_frame_dim and (bb[3] - bb[1]) >= min_frame_dim:
            frames.append((rid, bb))

    def _box_contains(outer, inner, tol=1.0):
        return (outer[0] - tol <= inner[0] and outer[1] - tol <= inner[1]
                and outer[2] + tol >= inner[2] and outer[3] + tol >= inner[3])

    def _box_gap(b1, b2):
        gx = max(0.0, max(b1[0] - b2[2], b2[0] - b1[2]))
        gy = max(0.0, max(b1[1] - b2[3], b2[1] - b1[3]))
        return math.hypot(gx, gy)

    if has_rects_field and len(comps) >= min_parts_for_frame and len(frames) == 0:
        add("WARN", "SCH.AESTH.MISSING_MODULE_FRAMES",
            f"当前页含 {len(comps)} 个器件但未绘制功能模块分区框，建议按电路类型（电源/MCU/485/接口/传感器等）分色虚线框隔开",
            components=len(comps))

    for i in range(len(frames)):
        r1, b1 = frames[i]
        for j in range(i + 1, len(frames)):
            r2, b2 = frames[j]
            if _box_contains(b1, b2, snap_tol) or _box_contains(b2, b1, snap_tol):
                continue
            ov = _bbox_overlap_size(b1, b2)
            if ov >= min_ov:
                add("BLOCK", "SCH.AESTH.FRAME_OVERLAP",
                    f"功能模块框 {r1} 与 {r2} 重叠（最小重叠深度 {ov:.1f} 单位），同级电路分区必须在图面上清晰隔开",
                    ids=[r1, r2])
            else:
                gap = _box_gap(b1, b2)
                if gap < min_frame_gap:
                    add("WARN", "SCH.AESTH.FRAME_GAP_NARROW",
                        f"功能模块框 {r1} 与 {r2} 间距仅 {gap:.1f} 单位（建议 ≥ {min_frame_gap:.0f} 单位保留清晰隔离通道）",
                        ids=[r1, r2], gap=round(gap, 2))
        for ref, cb in comps:
            if cb is None:
                continue
            inner = _shrink_bbox(cb, inset_ratio)
            if inner is None:
                continue
            if _bbox_overlap_size(b1, inner) >= min_ov and not _box_contains(b1, inner, snap_tol):
                add("WARN", "SCH.AESTH.FRAME_CUTS_PART",
                    f"器件 {ref} 跨压在功能模块框 {r1} 边界线上，请调整模块框范围或器件位置",
                    id=r1, ref=ref)

    # 7) 元器件可见位号/参数值属性统一朝向与零遮挡检查（仅当输入含 comp_attrs 字段时执行）
    attrs_in = data.get("comp_attrs") or []
    if not isinstance(attrs_in, list):
        raise ValueError("comp_attrs 必须为数组")
    comp_attrs = []
    for idx, a in enumerate(attrs_in):
        if not isinstance(a, dict):
            raise ValueError(f"comp_attrs[{idx}] 不是对象")
        aid = str(a.get("id") or f"A_{idx}")
        ref = str(a.get("ref") or "")
        key = str(a.get("key") or "")
        rot = _norm_deg(a.get("rotation", 0))
        bb = _norm_bbox(a.get("bbox"), f"comp_attrs[{idx}] ({ref}.{key})")
        comp_attrs.append((aid, ref, key, bb))
        if rot not in allowed_attr:
            add("WARN", "SCH.AESTH.ATTR_ORIENTATION",
                f"元器件标识 {ref}.{key} 旋转角为 {rot}°（应统一为 {sorted(allowed_attr)}° 水平正向阅读）",
                id=aid, ref=ref, key=key, rotation=rot)

    all_wire_segs_flat = [(sid, p1, p2) for segs in net_segs.values() for (sid, p1, p2) in segs]
    def _rb(b):
        return [round(v, 2) for v in b] if b is not None else None
    for i in range(len(comp_attrs)):
        a1, r1, k1, b1 = comp_attrs[i]
        if b1 is None:
            continue
        for j in range(i + 1, len(comp_attrs)):
            a2, r2, k2, b2 = comp_attrs[j]
            if b2 is None:
                continue
            ov = _bbox_overlap_size(b1, b2)
            if ov >= min_ov:
                add("WARN", "SCH.AESTH.ATTR_OVERLAP",
                    f"元器件标识 {r1}.{k1} 与 {r2}.{k2} 重叠遮挡（重叠 {ov:.1f} 单位）",
                    ids=[a1, a2], refs=[r1, r2], key=k1, bbox=_rb(b1))
        for ref_c, cb in comps:
            if cb is None:
                continue
            inner = _shrink_bbox(cb, inset_ratio)
            if inner is not None and _bbox_overlap_size(b1, inner) >= min_ov:
                add("WARN", "SCH.AESTH.ATTR_OVERLAP",
                    f"元器件标识 {r1}.{k1} 遮挡压在器件 {ref_c} 本体上",
                    id=a1, ref=r1, key=k1, target_ref=ref_c, bbox=_rb(b1))
        for sid, p1, p2 in all_wire_segs_flat:
            if _seg_intersects_bbox(p1, p2, b1):
                add("WARN", "SCH.AESTH.ATTR_OVERLAP",
                    f"元器件标识 {r1}.{k1} 被导线 {sid} 穿过遮挡",
                    id=a1, ref=r1, key=k1, wire=sid, bbox=_rb(b1))
                break
        for tid, txt, tb in texts:
            if tb is not None and _bbox_overlap_size(b1, tb) >= min_ov:
                add("WARN", "SCH.AESTH.ATTR_OVERLAP",
                    f"元器件标识 {r1}.{k1} 与页面文本 {txt or tid!r} 重叠遮挡",
                    id=a1, ref=r1, key=k1, text_id=tid, bbox=_rb(b1))
        for fid, fnm, fb in flag_boxes:
            if fb is not None and _bbox_overlap_size(b1, fb) >= min_ov:
                add("WARN", "SCH.AESTH.ATTR_OVERLAP",
                    f"元器件标识 {r1}.{k1} 与网络旗 {fnm} 重叠遮挡",
                    id=a1, ref=r1, key=k1, flag_id=fid, bbox=_rb(b1))
        for rid, frb in frames:
            if _bbox_overlap_size(b1, frb) >= min_ov and not _box_contains(frb, b1, snap_tol):
                add("WARN", "SCH.AESTH.ATTR_OVERLAP",
                    f"元器件标识 {r1}.{k1} 跨压在功能模块框 {rid} 边界线上",
                    id=a1, ref=r1, key=k1, frame_id=rid, bbox=_rb(b1))

    # 8) 网络标签与电源/地符号文字统一朝向检查（仅当输入含 net_attrs 字段时执行）
    net_attrs_in = data.get("net_attrs") or []
    if not isinstance(net_attrs_in, list):
        raise ValueError("net_attrs 必须为数组")
    for idx, na in enumerate(net_attrs_in):
        if not isinstance(na, dict):
            raise ValueError(f"net_attrs[{idx}] 不是对象")
        nid = str(na.get("id") or f"NA_{idx}")
        val = str(na.get("val") or "").strip()
        kind = str(na.get("kind") or "wire")
        rot = _norm_deg(na.get("rotation", 0))
        if val and rot not in allowed_attr:
            add("WARN", "SCH.AESTH.NETLABEL_ORIENTATION",
                f"{'网络旗' if kind == 'netflag' else '导线网络标签'} {val!r} 旋转角为 {rot}°（应统一为 {sorted(allowed_attr)}° 水平正向）",
                id=nid, kind=kind, net=val, rotation=rot)

    # 8b) 空网络旗与独立 _NETLABEL_（空/未接导线悬空孤立网络标签）硬阻断检查
    for nf in flags_in:
        if not isinstance(nf, dict):
            continue
        nf_net = str(nf.get("net") or nf.get("name") or "").strip()
        if not nf_net:
            add("BLOCK", "SCH.AESTH.EMPTY_OR_ORPHAN_NETLABEL",
                f"存在空网络名称的网络旗 {nf.get('id') or '(unknown)'}，禁止保留空网络符号",
                id=str(nf.get("id") or ""))

    def _pt_on_any_wire(px, py):
        for _sid, (x1, y1), (x2, y2) in all_wire_segs_flat:
            min_x, max_x = (x1, x2) if x1 <= x2 else (x2, x1)
            min_y, max_y = (y1, y2) if y1 <= y2 else (y2, y1)
            if min_x - snap_tol <= px <= max_x + snap_tol and min_y - snap_tol <= py <= max_y + snap_tol:
                if abs(x2 - x1) <= snap_tol and abs(px - x1) <= snap_tol:
                    return True
                if abs(y2 - y1) <= snap_tol and abs(py - y1) <= snap_tol:
                    return True
        return False

    netlabels_in = data.get("netlabels") or []
    if not isinstance(netlabels_in, list):
        raise ValueError("netlabels 必须为数组")
    for idx, nl in enumerate(netlabels_in):
        if not isinstance(nl, dict):
            raise ValueError(f"netlabels[{idx}] 不是对象")
        lid = str(nl.get("id") or f"NL_{idx}")
        val = str(nl.get("val") or nl.get("value") or "").strip()
        nx, ny = nl.get("x"), nl.get("y")
        if not val:
            add("BLOCK", "SCH.AESTH.EMPTY_OR_ORPHAN_NETLABEL",
                f"存在空的独立网络标签 {lid} @({nx},{ny})，禁止残留空网络标签（请用 removeNetLabel 删除）",
                id=lid, x=nx, y=ny)
        elif isinstance(nx, (int, float)) and isinstance(ny, (int, float)) and not _pt_on_any_wire(float(nx), float(ny)):
            add("BLOCK", "SCH.AESTH.EMPTY_OR_ORPHAN_NETLABEL",
                f"存在未连接任何导线的悬空无用网络标签 '{val}' ({lid} @({nx},{ny}))，请用 removeNetLabel 删除",
                id=lid, val=val, x=nx, y=ny)

    # 9) 对外/调试/传感器连接器引脚标注完整性检查（在线模式或显式含 rects/check_connectors 时启用）
    if (data.get("source") == "live" or has_rects_field or data.get("check_connectors")) and conn_prefixes:
        conn_re = re.compile(r"^(" + "|".join(re.escape(p) for p in conn_prefixes) + r")(\d+)$", re.IGNORECASE)
        all_text_blob = "\n".join(txt for _tid, txt, _tb in texts if txt)
        # 支持同类批量端子范围标注（如 CN1~CN8、CN1-CN8、CN1..CN8、CN1-8）
        labeled_refs = set()
        range_re = re.compile(
            r"(?<![A-Za-z0-9_])(" + "|".join(re.escape(p) for p in conn_prefixes) + r")(\d+)\s*(?:~|～|-|–|—|\.\.)\s*(?:(\1))?(\d+)(?![A-Za-z0-9_])",
            re.IGNORECASE,
        )
        for rm in range_re.finditer(all_text_blob):
            pref_u = rm.group(1).upper()
            n1, n2 = int(rm.group(2)), int(rm.group(4))
            if 0 <= n2 - n1 <= 64:
                for n in range(n1, n2 + 1):
                    labeled_refs.add(f"{pref_u}{n}")
        for ref_c, _cb in comps:
            if not conn_re.match(ref_c):
                continue
            if ref_c.upper() in labeled_refs:
                continue
            ref_pat = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(ref_c) + r"(?![A-Za-z0-9_])", re.IGNORECASE)
            if not ref_pat.search(all_text_blob):
                add("WARN", "SCH.AESTH.CONNECTOR_UNLABELED",
                    f"连接器 {ref_c} 缺少清晰的接口引脚定义标注块（建议在模块框内就近列出 {ref_c} 接口用途、型号与逐脚网络定义）",
                    ref=ref_c)

    comp_bbox_cnt = sum(1 for _ref, bb in comps if bb is not None)
    flag_bbox_cnt = sum(1 for _fid, _nm, bb in flag_boxes if bb is not None)
    text_bbox_cnt = sum(1 for _tid, _txt, bb in texts if bb is not None)
    if data.get("source") == "live":
        if len(comps) == 0 and seg_total == 0 and len(flags_in) == 0:
            if data.get("info_page") is True:
                if (data.get("info_only_verified") is not True or not data.get("page_uuid")
                        or not sheet or sheet[2] <= sheet[0] or sheet[3] <= sheet[1]
                        or not texts or wires_in or not all(
                            txt.strip() and bb and bb[2] > bb[0] and bb[3] > bb[1]
                            for _, txt, bb in texts)):
                    raise ValueError("说明页缺少有效图框、文本包络或完整的只读采集证据")
                add("WARN", "SCH.AESTH.INFO_PAGE", "已声明纯说明页，仅检查版面")
            else:
                raise ValueError("在线原理图页未采集到任何器件、网络旗或导线（疑似空页或 API 结构变化），按 Fail-Closed 拒绝假 PASS")
        if (len(comps) > 0 and comp_bbox_cnt == 0) or (len(flags_in) > 0 and flag_bbox_cnt == 0):
            raise ValueError(
                f"在线原理图页 BBox 采集全部失败（器件有框 {comp_bbox_cnt}/{len(comps)}、网络旗有框 {flag_bbox_cnt}/{len(flags_in)}），"
                "无法可靠检查重叠/出框/穿本体，按 Fail-Closed 拒绝假 PASS"
            )
    block_cnt = sum(1 for x in issues if x["severity"] == "BLOCK")
    warn_cnt = sum(1 for x in issues if x["severity"] == "WARN")
    overall = "BLOCK" if block_cnt else ("PASS_WITH_WARN" if warn_cnt else "PASS")
    return {
        "overall": overall,
        "page_uuid": data.get("page_uuid"),
        "page": data.get("page") or "page-1",
        "counts": {
            "components": len(comps),
            "netflags": len(flags_in),
            "texts": len(texts),
            "wire_segments": seg_total,
            "module_frames": len(frames),
            "comp_attrs": len(comp_attrs),
            "net_attrs": len(net_attrs_in),
            "blocks": block_cnt,
            "warns": warn_cnt,
        },
        "coverage": {
            "components_with_bbox": comp_bbox_cnt,
            "netflags_with_bbox": flag_bbox_cnt,
            "texts_with_bbox": text_bbox_cnt,
            "has_sheet_bbox": sheet is not None,
        },
        "occupancy": round(occupancy, 4) if occupancy is not None else None,
        "issues": issues,
    }


def _extract_epru_netlabels(doc_zip_b64):
    """从 getDocumentFile() 返回的归档 .epru 源码中提取所有现存独立 _NETLABEL_（避开 getAll() 漏报盲区 SC-15）。"""
    if not doc_zip_b64 or not isinstance(doc_zip_b64, str):
        return []
    try:
        raw = base64.b64decode(doc_zip_b64)
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except Exception:
        return []
    dec = json.JSONDecoder()
    active = {}
    for nm in zf.namelist():
        if not nm.endswith(".epru"):
            continue
        txt = zf.read(nm).decode("utf-8", errors="replace")
        for line in txt.splitlines():
            if "||" not in line:
                continue
            p0, p1 = line.split("||", 1)
            try:
                h, _ = dec.raw_decode(p0.strip())
            except Exception:
                continue
            lid = h.get("id")
            if not lid:
                continue
            if h.get("op") == "DEL" or h.get("type") == "DEL" or p1.strip() == "null":
                active.pop(lid, None)
                continue
            if "_NETLABEL_" in p1:
                try:
                    b, _ = dec.raw_decode(p1.strip())
                except Exception:
                    continue
                if b.get("key") == "_NETLABEL_":
                    ex, ey = b.get("x"), b.get("y")
                    active[lid] = {
                        "id": str(lid),
                        "val": str(b.get("value") or ""),
                        "x": ex,
                        "y": (-ey if isinstance(ey, (int, float)) else ey),
                    }
            elif lid in active and '"del":true' in p1:
                active.pop(lid, None)
    return list(active.values())


def _hydrate_live_page(res):
    if isinstance(res, dict) and res.get("doc_zip_b64"):
        res["netlabels"] = _extract_epru_netlabels(res.pop("doc_zip_b64"))
    return res


def _fetch_live(page_filter=None, all_pages=False):
    if not page_filter and not all_pages:
        res = bc.execute(LIVE_SCH_JS.replace("__SCH__", str(DOC_TYPE_SCH)))
        if not isinstance(res, dict):
            raise bc.BridgeError(f"CLI 返回值不是对象（{type(res).__name__}）")
        if res.get("docType") != DOC_TYPE_SCH:
            raise bc.BridgeError(f"当前文档类型={res.get('docType')}，不是原理图页（documentType=1）")
        return [_hydrate_live_page(res)]

    # 按指定页名/UUID 或遍历当前原理图全部图页（结束自动恢复原激活页签）
    inner = LIVE_SCH_JS.replace("__SCH__", str(DOC_TYPE_SCH))
    multi_js = f"""
const orig = await eda.dmt_SelectControl.getCurrentDocumentInfo();
const allSch = (await eda.dmt_Schematic.getAllSchematicsInfo()) || [];
const pageFilter = {json.dumps(page_filter)};
const allPages = {json.dumps(bool(all_pages))};
let targets = [];
if (pageFilter) {{
  for (const s of allSch) {{
    for (const pg of (s.page || [])) {{
      if (pg.uuid === pageFilter || pg.name === pageFilter) targets.push({{ uuid: pg.uuid, name: pg.name }});
    }}
  }}
  if (!targets.length) throw new Error('未找到匹配的原理图页：' + pageFilter);
}} else if (allPages) {{
  const curUuid = orig && orig.uuid;
  let matchedSch = allSch.find(s => (s.page || []).some(pg => pg.uuid === curUuid));
  if (!matchedSch && allSch.length === 1) matchedSch = allSch[0];
  if (!matchedSch) throw new Error('无法定位当前激活页所属原理图，请先打开目标原理图或传 --page');
  targets = (matchedSch.page || []).map(pg => ({{ uuid: pg.uuid, name: pg.name }}));
}}
const collectOne = async () => {{
{inner}
}};
const pages = [];
try {{
  for (const t of targets) {{
    const tabId = await eda.dmt_EditorControl.openDocument(t.uuid);
    if (tabId && eda.dmt_EditorControl.waitForDocumentReady) {{
      await eda.dmt_EditorControl.waitForDocumentReady(tabId, 30000);
    }}
    await eda.dmt_EditorControl.activateDocument(tabId);
    const one = await collectOne();
    if (!one || one.page_uuid !== t.uuid) throw Error("原理图页 UUID 不符 " + t.uuid);
    if (one && !one.page) one.page = t.name || t.uuid;
    else if (one && t.name) one.page = `${{t.name}} (${{t.uuid}})`;
    pages.push(one);
  }}
}} finally {{
  if (orig && orig.uuid) {{
    try {{ const tab = await eda.dmt_EditorControl.openDocument(orig.uuid); await eda.dmt_EditorControl.activateDocument(tab); }} catch (e) {{}}
  }}
}}
return {{ pages }};
"""
    res = bc.execute(multi_js)
    if not isinstance(res, dict) or not isinstance(res.get("pages"), list):
        raise bc.BridgeError("多页采集返回格式异常")
    return [_hydrate_live_page(pg) for pg in res["pages"]]


def _write_json(path_str, payload, overwrite=False):
    p = Path(path_str)
    if p.exists() and not overwrite:
        raise ValueError(f"输出文件已存在，拒绝覆盖：{p}（如需覆盖请显式传 --overwrite）")
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _issue_sig(it):
    return (
        str(it.get("severity") or ""),
        str(it.get("code") or ""),
        str(it.get("detail") or ""),
    )


def diff_aesthetics_reports(base_rep, cur_rep):
    """增量差分：仅识别相对基线新增的排版缺陷与整理项，避免重复复审已确认的历史项。"""
    if not isinstance(base_rep, dict) or not isinstance(base_rep.get("issues"), list):
        raise ValueError("baseline 报告缺少 issues 数组")
    base_sigs = {_issue_sig(x) for x in base_rep["issues"] if isinstance(x, dict)}
    cur_issues = [x for x in (cur_rep.get("issues") or []) if isinstance(x, dict)]
    cur_sigs = {_issue_sig(x) for x in cur_issues}
    new_issues = [x for x in cur_issues if _issue_sig(x) not in base_sigs]
    unchanged_cnt = len(cur_issues) - len(new_issues)
    resolved_cnt = len(base_sigs - cur_sigs)
    return {
        "new_issues": new_issues,
        "new_blocks": sum(1 for x in new_issues if x.get("severity") == "BLOCK"),
        "new_warns": sum(1 for x in new_issues if x.get("severity") != "BLOCK"),
        "unchanged_count": unchanged_cnt,
        "resolved_count": resolved_cnt,
    }


def check_source_ids(text):
    """Check one flattened SCH_PAGE, not an append-only project history."""
    ids, uuid, clashes = {}, None, []
    lines = text.rstrip().split("\n")
    for line_no, line in enumerate(lines, 1):
        if not line.strip():
            continue
        header, sep, body = line.rstrip().partition("||")
        if not sep or (line_no != len(lines) and not body.endswith("|")):
            raise ValueError(f"第 {line_no} 行记录不完整")
        h, v = json.loads(header), json.loads(body[:-1] if body.endswith("|") else body)
        if not isinstance(h, dict) or not isinstance(v, dict) or not h.get("type"):
            raise ValueError(f"第 {line_no} 行不是当前状态记录")
        kind = h["type"]
        if kind == "DOCHEAD":
            if uuid or ids or v.get("docType") != "SCH_PAGE" or not v.get("uuid"):
                raise ValueError("仅接受单页 SCH_PAGE 当前快照")
            uuid = v["uuid"]
            continue
        key = h.get("id")
        if not uuid or not isinstance(key, str) or not key:
            raise ValueError(f"第 {line_no} 行缺少页头或图元 ID")
        if key in ids:
            clashes.append((key, ids[key], (kind, line_no)))
        else:
            ids[key] = (kind, line_no)
    if not uuid or not ids:
        raise ValueError("无有效图元")
    return {"page_uuid": uuid, "unique_ids": len(ids), "duplicate_ids": clashes}


def diff_page_sets(base, current):
    def indexed(rows):
        if not isinstance(rows, list) or not rows:
            raise ValueError("缺少多页报告")
        result = {}
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("issues"), list):
                raise ValueError("多页报告内容无效")
            key = row.get("page_uuid") or row.get("page")
            if not key or key in result:
                raise ValueError("图页标识缺失或重复")
            result[key] = row
        return result

    previous = indexed(base.get("pages") if isinstance(base, dict) else None)
    now = indexed(current)
    if previous.keys() != now.keys():
        raise ValueError("图页集合与基线不一致，请核对增删页或重新采集基线")
    for key, rep in now.items():
        rep["delta"] = diff_aesthetics_reports(previous[key], rep)
    return {k: sum(r["delta"][k] for r in current)
            for k in ("new_blocks", "new_warns", "resolved_count", "unchanged_count")}


def main(argv=None):
    ap = argparse.ArgumentParser(description="原理图美观性与可读性轻量守卫（零前置 spec，离线/内置 CLI 只读；支持 --baseline 增量差分）")
    ap.add_argument("--input", help="离线原理图 JSON（不传则经内置 CLI 只读采集当前原理图页）")
    ap.add_argument("--page", help="在线模式下指定原理图页名或 UUID（检完自动恢复原页签）")
    ap.add_argument("--check-source", help="仅校验单页当前源码快照的记录与跨类型 ID 唯一性")
    ap.add_argument("--info-page", action="append", default=[], metavar="UUID",
                    help="按 UUID 声明已核对的纯说明页，可重复传入")
    ap.add_argument("--all-pages", action="store_true", help="在线模式下遍历当前原理图全部图页（检完自动恢复原页签）")
    ap.add_argument("--baseline", help="上次体检报告 JSON（增量模式：仅输出新增问题，跳过历史未变项）")
    ap.add_argument("--json-out", help="完整报告输出路径（默认拒绝覆盖）")
    ap.add_argument("--overwrite", action="store_true", help="允许覆盖已有报告文件")
    a = ap.parse_args(argv)
    try:
        cfg = load_aesthetics_rules()
        if a.check_source:
            if a.input or a.page or a.all_pages or a.info_page or a.baseline:
                raise ValueError("--check-source 是单独的离线预检模式")
            result = check_source_ids(Path(a.check_source).read_text(encoding="utf-8-sig"))
            if a.json_out:
                _write_json(a.json_out, result, overwrite=a.overwrite)
            print(json.dumps(result, ensure_ascii=False))
            return int(bool(result["duplicate_ids"]))
        if a.input:
            raws = [json.loads(Path(a.input).read_text(encoding="utf-8"))]
        else:
            raws = _fetch_live(page_filter=a.page, all_pages=a.all_pages)
        if not raws or any(not isinstance(raw, dict) for raw in raws):
            raise ValueError("未采集到有效图页")
        if set(a.info_page) - {raw.get("page_uuid") for raw in raws}:
            raise ValueError("声明的说明页 UUID 未采集到")
        for raw in raws:
            raw["info_page"] = raw.get("page_uuid") in a.info_page
        reps = [audit_aesthetics(raw, cfg) for raw in raws]
        if len(reps) > 1:
            combined = {
                "overall": "BLOCK" if any(r["overall"] == "BLOCK" for r in reps) else (
                    "PASS_WITH_WARN" if any(r["overall"] == "PASS_WITH_WARN" for r in reps) else "PASS"
                ),
                "pages": reps,
                "total_blocks": sum(r["counts"]["blocks"] for r in reps),
                "total_warns": sum(r["counts"]["warns"] for r in reps),
            }
            if a.baseline:
                combined["delta"] = diff_page_sets(json.loads(Path(a.baseline).read_text(encoding="utf-8")), reps)
                print("多页增量", combined["delta"])
            if a.json_out:
                _write_json(a.json_out, combined, overwrite=a.overwrite)
            for rep in reps:
                c = rep["counts"]
                print(f"原理图美观性体检｜页 {rep['page']}｜器件 {c['components']}｜导线 {c['wire_segments']} 段｜"
                      f"BLOCK {c['blocks']} / WARN {c['warns']}")
                for it in rep["issues"][:15]:
                    tag = "【阻断级】" if it["severity"] == "BLOCK" else "【整理项】"
                    print(f"  {tag} [{it['code']}] {it['detail']}")
            if a.baseline:
                return int(combined["delta"]["new_blocks"] > 0)
            return 1 if combined["overall"] == "BLOCK" else 0
        rep = reps[0]
        delta = None
        if a.baseline:
            base_rep = json.loads(Path(a.baseline).read_text(encoding="utf-8"))
            if rep.get("page_uuid") and base_rep.get("page_uuid") and rep["page_uuid"] != base_rep["page_uuid"]:
                raise ValueError("页 UUID 与基线不一致")
            delta = diff_aesthetics_reports(base_rep, rep)
            rep["delta"] = delta
        if a.json_out:
            _write_json(a.json_out, rep, overwrite=a.overwrite)
    except (bc.BridgeError, ValueError, TypeError, KeyError, OSError, json.JSONDecodeError) as e:
        msg = str(e)
        print(msg if msg.startswith("BLOCKED:") else f"BLOCKED: {msg}", file=sys.stderr)
        return 2

    c = rep["counts"]
    if delta is not None:
        print(
            f"原理图增量美观体检｜页 {rep['page']}｜新增 BLOCK {delta['new_blocks']} / 新增 WARN {delta['new_warns']}｜"
            f"已消除 {delta['resolved_count']} 项｜跳过历史未变 {delta['unchanged_count']} 项"
        )
        for it in delta["new_issues"][:30]:
            tag = "【新增阻断】" if it["severity"] == "BLOCK" else "【新增整理】"
            print(f"  {tag} [{it['code']}] {it['detail']}")
        hist_blocks = max(0, c["blocks"] - delta["new_blocks"])
        if delta["new_blocks"] == 0:
            hist_note = f"（HISTORICAL_BLOCK={hist_blocks}，最终 G1 放行前须跑全量体检清零）" if hist_blocks else "（历史未变项已自动跳过）"
            print(f"PASS  本次改动零新增阻断级排版缺陷{hist_note}")
            return 0
        return 1
    print(f"原理图美观性体检｜页 {rep['page']}｜器件 {c['components']}｜导线 {c['wire_segments']} 段｜"
          f"BLOCK {c['blocks']} / WARN {c['warns']}")
    for it in rep["issues"][:30]:
        tag = "【阻断级】" if it["severity"] == "BLOCK" else "【整理项】"
        print(f"  {tag} [{it['code']}] {it['detail']}")
    if len(rep["issues"]) > 30:
        print(f"  … 其余 {len(rep['issues']) - 30} 项见 --json-out")
    if rep["overall"] == "BLOCK":
        print("结论：检出影响可读性的硬排版缺陷（斜线/四线十字结/导线穿本体/器件重叠/出框），请整理后复测")
        return 1
    if rep["overall"] == "PASS_WITH_WARN":
        print("结论：无硬排版缺陷，但存在上述视觉整理建议（电源/地方向、压字、碎折线等），建议顺手修正")
        return 0
    print("PASS  原理图版面整洁：正交连线、零四线十字结、零压字与器件碰撞")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.exit(main())
