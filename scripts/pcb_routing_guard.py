#!/usr/bin/env python3
"""PCB 布局布线红线守卫：机械孔白名单前后对账 + 稳定性与效率全维度布线守卫。

支持离线（读取 JSON 文件）与在线只读（经内置 CLI 采当前 PCB 图元）两种模式；
全部判定阈值从 data/design-rules.json 读取，脚本内不写裸阈值。

子命令：
  snapshot           冻结当前 PCB 的受保护机械孔白名单（锁定对象 / 无网络大孔 / 定位孔）
  snapshot-board     一次 CLI 调用拉取全板统一快照（孔/器件+BBox/焊盘/走线/过孔/圆弧/铺铜/Fill/NO_FILLS），供全部守卫与 pcb_teardrop 离线复用
  render-svg         纯标准库离线分层 SVG 预览渲染（从 board_snapshot.json 输出可目视检查的矢量图，补齐 BR-06 拦截后的读图链路）
  verify-holes       比对当前 PCB 与基线快照，断言受保护机械孔数量、坐标、孔径与锁定状态一致
  verify-frozen      旧板增量改版冻结区守卫：比对改版前/后全板快照，断言未涉及改动网络的既有器件位置、走线与过孔 100% 未被误改或误删（PC-12）
  check-overlaps     零配置全板器件全包络重叠与板框越界硬守卫（硬拦同层器件/焊盘叠压与出板框，告警过紧净距与近板边，PC-08）
  check-placement    布局前/后校验：自动运行全板器件防重叠/板框硬守卫，并按可选 rules 校验块级距离约束（near <= max_mm / apart >= min_mm）
  check-routing      扫描铜层走线/过孔/铺铜，硬拦截锐角(<80°)、90° L 形直角、任意角度斜线与悬空死端残线，并告警超长 45° 跨区斜线、换层缺回流地孔、双层板底层割地、单网过多过孔、盘中孔、贴片焊盘拐角斜出/偏心出线及泪滴缺失
  check-diff-pairs   差分对连接距离与对称性专项审计：校验对内等长差、紧耦合间距、换层过孔对称性与线宽一致性
  check-power-widths 布线后电源/大电流网络最小线宽语义审计（弥补原生 DRC 盲区）
  check-silkscreen   PCB 丝印位号与连接器引脚标注守卫：校验位号 0° 统一朝向、≥6mil 线宽、防压焊盘/互压及连接器引脚丝印
  audit-all          P4 一键七维综合守卫：复用 snapshot-board 或单次拉取同时完成机械孔/防重叠/布局/布线/差分对/电源线宽/丝印全检

退出码：0 通过（无阻断）；1 检出违例（BLOCK）；2 输入非法或 CLI 通道阻断（BLOCKED）。
"""
import argparse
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
import pcb_escape as escape
import cli_client as bc  # noqa: E402  # 纯内置 CLI 通道

DOC_TYPE_PCB = 3
MIL_PER_MM = 1000 / 25.4

_GND_NET_RE = re.compile(
    r"^(?:[ADPSCEFV]?GND\d*(?:_.*)?|.*_GND\d*|[AD]?VSS\d*(?:_.*)?|.*_VSS\d*|0V)$",
    re.IGNORECASE,
)
_PWR_NET_RE = re.compile(
    r"^(?:V(?:CC|DD|IN|OUT|BUS|BAT|SYS|CORE|IO|REF|PP|EE|NEG|POS|USB|REG|SW|BOOT|DRV)\d*(?:_.*)?"
    r"|[ADP]V(?:CC|DD)\d*(?:_.*)?"
    r"|[+-]?\d+(?:[._V]\d*)?V\d*(?:_.*)?"
    r"|(?:PWR|POWER)(?:_.*)?"
    r"|.*_(?:VCC|VDD|VIN|VOUT|VBUS|VBAT|PWR|3V3|5V|12V|24V))$",
    re.IGNORECASE,
)


def _is_gnd_net(net):
    s = str(net or "").strip()
    return bool(s and _GND_NET_RE.match(s))


def _is_power_net(net):
    s = str(net or "").strip()
    return bool(s and (_is_gnd_net(s) or _PWR_NET_RE.match(s)))

LIVE_SNAPSHOT_JS = r"""
const d = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (!d || d.documentType !== __PCB__) { return { docType: d ? d.documentType : null }; }
const holes = [];
const readNum = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const vias = (await eda.pcb_PrimitiveVia.getAll()) || [];
for (const v of vias) {
  const id = typeof v.getState_PrimitiveId === 'function' ? v.getState_PrimitiveId() : (v.primitiveId || null);
  const net = typeof v.getState_Net === 'function' ? v.getState_Net() : (v.net || '');
  const x = typeof v.getState_X === 'function' ? v.getState_X() : v.x;
  const y = typeof v.getState_Y === 'function' ? v.getState_Y() : v.y;
  const hole = typeof v.getState_HoleDiameter === 'function' ? v.getState_HoleDiameter() : v.holeDiameter;
  const dia = typeof v.getState_Diameter === 'function' ? v.getState_Diameter() : v.diameter;
  const locked = typeof v.getState_PrimitiveLock === 'function' ? !!v.getState_PrimitiveLock() : !!v.primitiveLock;
  holes.push({
    id: String(id || ('via_' + holes.length)),
    kind: 'via',
    net: net || '',
    x: readNum(x),
    y: readNum(y),
    hole_dia_mil: readNum(hole),
    outer_dia_mil: readNum(dia),
    locked
  });
}
const pads = (await eda.pcb_PrimitivePad.getAll()) || [];
for (const p of pads) {
  const hole = typeof p.getState_Hole === 'function' ? p.getState_Hole() : p.hole;
  const hDia = (hole && typeof hole.diameter === 'number') ? hole.diameter : (Array.isArray(hole) && typeof hole[1] === 'number' ? hole[1] : null);
  if (!hDia) continue;
  const id = typeof p.getState_PrimitiveId === 'function' ? p.getState_PrimitiveId() : (p.primitiveId || null);
  const net = typeof p.getState_Net === 'function' ? p.getState_Net() : (p.net || '');
  const x = typeof p.getState_X === 'function' ? p.getState_X() : p.x;
  const y = typeof p.getState_Y === 'function' ? p.getState_Y() : p.y;
  const locked = typeof p.getState_PrimitiveLock === 'function' ? !!p.getState_PrimitiveLock() : !!p.primitiveLock;
  holes.push({
    id: String(id || ('pad_' + holes.length)),
    kind: 'pad_hole',
    net: net || '',
    x: readNum(x),
    y: readNum(y),
    hole_dia_mil: readNum(hDia),
    outer_dia_mil: null,
    locked
  });
}
if (eda.pcb_PrimitiveHole && typeof eda.pcb_PrimitiveHole.getAll === 'function') {
  const npths = (await eda.pcb_PrimitiveHole.getAll()) || [];
  for (const h of npths) {
    const id = typeof h.getState_PrimitiveId === 'function' ? h.getState_PrimitiveId() : (h.primitiveId || null);
    const x = typeof h.getState_X === 'function' ? h.getState_X() : h.x;
    const y = typeof h.getState_Y === 'function' ? h.getState_Y() : h.y;
    const rawDia = typeof h.getState_Diameter === 'function' ? h.getState_Diameter()
      : (typeof h.getState_HoleDiameter === 'function' ? h.getState_HoleDiameter() : (h.diameter ?? h.holeDiameter));
    const hDia = readNum(rawDia);
    if (!hDia) continue;
    const locked = typeof h.getState_PrimitiveLock === 'function' ? !!h.getState_PrimitiveLock() : !!h.primitiveLock;
    holes.push({
      id: String(id || ('hole_' + holes.length)),
      kind: 'hole',
      net: '',
      x: readNum(x),
      y: readNum(y),
      hole_dia_mil: hDia,
      outer_dia_mil: null,
      locked
    });
  }
}
return { docType: d.documentType, unit: 'pcb_mil', holes };
"""

LIVE_ROUTING_JS = r"""
const d = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (!d || d.documentType !== __PCB__) { return { docType: d ? d.documentType : null }; }
const tracks = [];
const lines = (await eda.pcb_PrimitiveLine.getAll()) || [];
for (const l of lines) {
  const layer = typeof l.getState_Layer === 'function' ? l.getState_Layer() : l.layer;
  if (layer !== 1 && layer !== 2 && !(layer >= 15 && layer <= 44)) continue;
    tracks.push({
    id: String(typeof l.getState_PrimitiveId === 'function' ? l.getState_PrimitiveId() : (l.primitiveId || ('L_' + tracks.length))),
    net: String((typeof l.getState_Net === 'function' ? l.getState_Net() : l.net) || ''),
    layer: Number(layer),
    width_mil: Number(typeof l.getState_LineWidth === 'function' ? l.getState_LineWidth() : (l.lineWidth || 0)),
    x1: Number(typeof l.getState_StartX === 'function' ? l.getState_StartX() : l.startX),
    y1: Number(typeof l.getState_StartY === 'function' ? l.getState_StartY() : l.startY),
    x2: Number(typeof l.getState_EndX === 'function' ? l.getState_EndX() : l.endX),
    y2: Number(typeof l.getState_EndY === 'function' ? l.getState_EndY() : l.endY)
  });
}
const polylines = [];
if (eda.pcb_PrimitivePolyline && typeof eda.pcb_PrimitivePolyline.getAll === 'function') {
  const pls = (await eda.pcb_PrimitivePolyline.getAll()) || [];
  for (const pl of pls) {
    const layer = typeof pl.getState_Layer === 'function' ? pl.getState_Layer() : pl.layer;
    if (layer !== 1 && layer !== 2 && !(layer >= 15 && layer <= 44)) continue;
    const poly = typeof pl.getState_Polygon === 'function' ? pl.getState_Polygon() : pl.polygon;
    const raw = poly && typeof poly.getSource === 'function' ? poly.getSource() : (Array.isArray(poly) ? poly : null);
    if (!Array.isArray(raw)) continue;
    polylines.push({
      id: String(typeof pl.getState_PrimitiveId === 'function' ? pl.getState_PrimitiveId() : (pl.primitiveId || ('P_' + polylines.length))),
      net: String((typeof pl.getState_Net === 'function' ? pl.getState_Net() : pl.net) || ''),
      layer: Number(layer),
      width_mil: Number(typeof pl.getState_LineWidth === 'function' ? pl.getState_LineWidth() : (pl.lineWidth || 0)),
      raw_polygon: raw
    });
  }
}
const pad_centers = [];
const pads = (await eda.pcb_PrimitivePad.getAll()) || [];
for (const p of pads) {
  const x = typeof p.getState_X === 'function' ? p.getState_X() : p.x;
  const y = typeof p.getState_Y === 'function' ? p.getState_Y() : p.y;
  const layer = typeof p.getState_Layer === 'function' ? p.getState_Layer() : p.layer;
  const net = String((typeof p.getState_Net === 'function' ? p.getState_Net() : p.net) || '');
  const hole = typeof p.getState_Hole === 'function' ? p.getState_Hole() : p.hole;
  const hDia = (hole && typeof hole.diameter === 'number') ? hole.diameter : (Array.isArray(hole) && typeof hole[1] === 'number' ? hole[1] : 0);
  const hasHole = hDia > 0;
  const rot = typeof p.getState_Rotation === 'function' ? p.getState_Rotation() : p.rotation;
  const padShape = typeof p.getState_Pad === 'function' ? p.getState_Pad() : p.pad;
  let pw = null, ph = null;
  if (Array.isArray(padShape) && padShape.length >= 3 && typeof padShape[1] === 'number' && typeof padShape[2] === 'number') {
    const sh = String(padShape[0] || '').toUpperCase();
    if (sh === 'NGON') {
      pw = padShape[1]; ph = padShape[1];
    } else if (sh === 'ELLIPSE' && hDia > 0 && (padShape[1] < hDia || padShape[2] < hDia)) {
      const dMax = Math.max(padShape[1], padShape[2]);
      pw = dMax; ph = dMax;
    } else {
      pw = padShape[1]; ph = padShape[2];
    }
  }
  if (typeof x === 'number' && typeof y === 'number') {
    pad_centers.push({
      net, x, y,
      layer: typeof layer === 'number' ? layer : null,
      is_th: hasHole || layer === 12,
      width_mil: pw, height_mil: ph,
      rotation: typeof rot === 'number' ? rot : 0
    });
  }
}
const via_centers = [];
const vias = (await eda.pcb_PrimitiveVia.getAll()) || [];
for (const v of vias) {
  const x = typeof v.getState_X === 'function' ? v.getState_X() : v.x;
  const y = typeof v.getState_Y === 'function' ? v.getState_Y() : v.y;
  const net = String((typeof v.getState_Net === 'function' ? v.getState_Net() : v.net) || '');
  const hole = typeof v.getState_HoleDiameter === 'function' ? v.getState_HoleDiameter() : v.holeDiameter;
  const dia = typeof v.getState_Diameter === 'function' ? v.getState_Diameter() : v.diameter;
  if (typeof x === 'number' && typeof y === 'number') {
    via_centers.push({
      net, x, y,
      hole_dia_mil: (typeof hole === 'number' && Number.isFinite(hole)) ? hole : null,
      outer_dia_mil: (typeof dia === 'number' && Number.isFinite(dia)) ? dia : null
    });
  }
}
const arc_endpoints = [];
if (eda.pcb_PrimitiveArc && typeof eda.pcb_PrimitiveArc.getAll === 'function') {
  try {
    const arcs = (await eda.pcb_PrimitiveArc.getAll()) || [];
    for (const a of arcs) {
      const layer = typeof a.getState_Layer === 'function' ? a.getState_Layer() : a.layer;
      if (layer !== 1 && layer !== 2 && !(layer >= 15 && layer <= 44)) continue;
      const net = String((typeof a.getState_Net === 'function' ? a.getState_Net() : a.net) || '');
      const sx = typeof a.getState_StartX === 'function' ? a.getState_StartX() : a.startX;
      const sy = typeof a.getState_StartY === 'function' ? a.getState_StartY() : a.startY;
      const ex = typeof a.getState_EndX === 'function' ? a.getState_EndX() : a.endX;
      const ey = typeof a.getState_EndY === 'function' ? a.getState_EndY() : a.endY;
      if (typeof sx === 'number' && typeof sy === 'number') arc_endpoints.push({ net, layer: Number(layer), x: sx, y: sy });
      if (typeof ex === 'number' && typeof ey === 'number') arc_endpoints.push({ net, layer: Number(layer), x: ex, y: ey });
    }
  } catch (e) {}
}
const pours = [];
if (eda.pcb_PrimitivePour && typeof eda.pcb_PrimitivePour.getAll === 'function') {
  try {
    const rawPours = (await eda.pcb_PrimitivePour.getAll()) || [];
    for (const pr of rawPours) {
      const layer = typeof pr.getState_Layer === 'function' ? pr.getState_Layer() : pr.layer;
      if (layer !== 1 && layer !== 2 && !(layer >= 15 && layer <= 44)) continue;
      const net = String((typeof pr.getState_Net === 'function' ? pr.getState_Net() : pr.net) || '');
      const id = String(typeof pr.getState_PrimitiveId === 'function' ? pr.getState_PrimitiveId() : (pr.primitiveId || ('POUR_' + pours.length)));
      const cp = (typeof pr.getState_ComplexPolygon === 'function' ? pr.getState_ComplexPolygon() : pr.complexPolygon);
      const outline = (cp && typeof cp.getSource === 'function') ? cp.getSource() : (Array.isArray(cp) ? cp : null);
      if (net) pours.push({ id, net, layer: Number(layer), outline });
    }
  } catch (e) {}
}
const fill_centers = [];
if (eda.pcb_PrimitiveFill && typeof eda.pcb_PrimitiveFill.getAll === 'function') {
  try {
    const rawFills = (await eda.pcb_PrimitiveFill.getAll()) || [];
    for (const fl of rawFills) {
      const layer = typeof fl.getState_Layer === 'function' ? fl.getState_Layer() : fl.layer;
      if (layer !== 1 && layer !== 2 && !(layer >= 15 && layer <= 44)) continue;
      const net = String((typeof fl.getState_Net === 'function' ? fl.getState_Net() : fl.net) || '');
      const poly = typeof fl.getState_ComplexPolygon === 'function' ? fl.getState_ComplexPolygon() : fl.complexPolygon;
      const src = poly && typeof poly.getSource === 'function' ? poly.getSource() : (Array.isArray(poly) ? poly : null);
      if (Array.isArray(src) && src.length >= 2 && typeof src[0] === 'number' && typeof src[1] === 'number') {
        const nums = src.filter(v => typeof v === 'number' && Number.isFinite(v));
        const fxs = [], fys = [];
        for (let i = 0; i + 1 < nums.length; i += 2) { fxs.push(nums[i]); fys.push(nums[i + 1]); }
        const rec = { net, layer: Number(layer), x: src[0], y: src[1] };
        if (fxs.length >= 2) rec.bbox = [Math.min(...fxs), Math.min(...fys), Math.max(...fxs), Math.max(...fys)];
        fill_centers.push(rec);
      }
    }
  } catch (e) {}
}
return { docType: d.documentType, unit: 'pcb_mil', complete_topology: true, tracks, polylines, pad_centers, via_centers, arc_endpoints, pours, fill_centers };
"""

LIVE_COMPONENTS_JS = r"""
const d = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (!d || d.documentType !== __PCB__) { return { docType: d ? d.documentType : null }; }
const components = [];
const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
for (const c of comps) {
  const ref = String((typeof c.getState_Designator === 'function' ? c.getState_Designator() : c.designator) || '').trim();
  const id = typeof c.getState_PrimitiveId === 'function' ? c.getState_PrimitiveId() : (c.primitiveId || null);
  const x = typeof c.getState_X === 'function' ? c.getState_X() : c.x;
  const y = typeof c.getState_Y === 'function' ? c.getState_Y() : c.y;
  const layer = typeof c.getState_Layer === 'function' ? c.getState_Layer() : c.layer;
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  let pMinX = Infinity, pMinY = Infinity, pMaxX = -Infinity, pMaxY = -Infinity;
  if (id && eda.pcb_Primitive && typeof eda.pcb_Primitive.getPrimitivesBBox === 'function') {
    try {
      const b = await eda.pcb_Primitive.getPrimitivesBBox([id]);
      if (b && typeof b.minX === 'number' && typeof b.maxX === 'number') {
        minX = Math.min(minX, b.minX); minY = Math.min(minY, b.minY);
        maxX = Math.max(maxX, b.maxX); maxY = Math.max(maxY, b.maxY);
      }
    } catch (e) {}
    try {
      const pins = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id)) || [];
      for (const p of pins) {
        const pid = typeof p.getState_PrimitiveId === 'function' ? p.getState_PrimitiveId() : p.primitiveId;
        if (!pid) continue;
        const pb = await eda.pcb_Primitive.getPrimitivesBBox([pid]);
        if (pb && typeof pb.minX === 'number' && typeof pb.maxX === 'number') {
          minX = Math.min(minX, pb.minX); minY = Math.min(minY, pb.minY);
          maxX = Math.max(maxX, pb.maxX); maxY = Math.max(maxY, pb.maxY);
          pMinX = Math.min(pMinX, pb.minX); pMinY = Math.min(pMinY, pb.minY);
          pMaxX = Math.max(pMaxX, pb.maxX); pMaxY = Math.max(pMaxY, pb.maxY);
        }
      }
    } catch (e) {}
  }
  const bbox = Number.isFinite(minX) ? [minX, minY, maxX, maxY] : null;
  const pad_bbox = Number.isFinite(pMinX) ? [pMinX, pMinY, pMaxX, pMaxY] : null;
  if (ref && typeof x === 'number' && typeof y === 'number') {
    components.push({ ref, x, y, bbox, pad_bbox, layer: typeof layer === 'number' ? layer : null });
  }
}
let board_circle = null;
let bMinX = Infinity, bMinY = Infinity, bMaxX = -Infinity, bMaxY = -Infinity;
try {
  if (eda.pcb_PrimitivePolyline && typeof eda.pcb_PrimitivePolyline.getAll === 'function') {
    const pls = (await eda.pcb_PrimitivePolyline.getAll()) || [];
    for (const pl of pls) {
      const lyr = typeof pl.getState_Layer === 'function' ? pl.getState_Layer() : pl.layer;
      if (lyr !== 11) continue;
      const pid = typeof pl.getState_PrimitiveId === 'function' ? pl.getState_PrimitiveId() : pl.primitiveId;
      const poly = typeof pl.getState_Polygon === 'function' ? pl.getState_Polygon() : pl.polygon;
      const raw = poly && poly.polygon ? poly.polygon : (poly && typeof poly.getSource === 'function' ? poly.getSource() : poly);
      if (Array.isArray(raw) && raw.length >= 4 && raw[0] === 'CIRCLE' && typeof raw[1] === 'number' && typeof raw[2] === 'number' && typeof raw[3] === 'number') {
        board_circle = { cx: raw[1], cy: raw[2], r: raw[3] };
      }
      if (pid && eda.pcb_Primitive && typeof eda.pcb_Primitive.getPrimitivesBBox === 'function') {
        const b = await eda.pcb_Primitive.getPrimitivesBBox([pid]);
        if (b && typeof b.minX === 'number') {
          bMinX = Math.min(bMinX, b.minX); bMinY = Math.min(bMinY, b.minY);
          bMaxX = Math.max(bMaxX, b.maxX); bMaxY = Math.max(bMaxY, b.maxY);
        }
      }
    }
  }
  if (eda.pcb_PrimitiveLine && typeof eda.pcb_PrimitiveLine.getAll === 'function') {
    const lns = (await eda.pcb_PrimitiveLine.getAll()) || [];
    for (const ln of lns) {
      const lyr = typeof ln.getState_Layer === 'function' ? ln.getState_Layer() : ln.layer;
      if (lyr !== 11) continue;
      const sx = typeof ln.getState_StartX === 'function' ? ln.getState_StartX() : ln.startX;
      const sy = typeof ln.getState_StartY === 'function' ? ln.getState_StartY() : ln.startY;
      const ex = typeof ln.getState_EndX === 'function' ? ln.getState_EndX() : ln.endX;
      const ey = typeof ln.getState_EndY === 'function' ? ln.getState_EndY() : ln.endY;
      if (typeof sx === 'number' && typeof ex === 'number') {
        bMinX = Math.min(bMinX, sx, ex); bMaxX = Math.max(bMaxX, sx, ex);
        bMinY = Math.min(bMinY, sy, ey); bMaxY = Math.max(bMaxY, sy, ey);
      }
    }
  }
} catch (e) {}
const board_bbox = Number.isFinite(bMinX) ? [bMinX, bMinY, bMaxX, bMaxY] : null;
return { docType: d.documentType, unit: 'pcb_mil', components, board_circle, board_bbox };
"""

LIVE_BOARD_SNAPSHOT_JS = r"""
const d = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (!d || d.documentType !== __PCB__) { return { docType: d ? d.documentType : null }; }
const rd = (obj, fn, prop, defv) => {
  if (obj && typeof obj[fn] === 'function') {
    const v = obj[fn]();
    if (v !== undefined && v !== null) return v;
  }
  return (obj && obj[prop] !== undefined && obj[prop] !== null) ? obj[prop] : defv;
};
const readNum = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : null);

const holes = [];
const via_centers = [];
const vias_td = [];
const rawVias = (await eda.pcb_PrimitiveVia.getAll()) || [];
for (const v of rawVias) {
  const id = String(rd(v, 'getState_PrimitiveId', 'primitiveId', '') || ('via_' + holes.length));
  const net = String(rd(v, 'getState_Net', 'net', '') || '');
  const x = readNum(rd(v, 'getState_X', 'x', null));
  const y = readNum(rd(v, 'getState_Y', 'y', null));
  const hole = readNum(rd(v, 'getState_HoleDiameter', 'holeDiameter', null));
  const dia = readNum(rd(v, 'getState_Diameter', 'diameter', null));
  const locked = !!rd(v, 'getState_PrimitiveLock', 'primitiveLock', false);
  holes.push({ id, kind: 'via', net, x, y, hole_dia_mil: hole, outer_dia_mil: dia, locked });
  if (x !== null && y !== null) {
    via_centers.push({ net, x, y, hole_dia_mil: hole, outer_dia_mil: dia });
    vias_td.push({ id, net, x, y, hole: hole || 0, dia: dia || 0 });
  }
}

const pad_centers = [];
const pads_td = [];
const padById = new Map();
const rawPads = (await eda.pcb_PrimitivePad.getAll()) || [];
for (const p of rawPads) {
  const id = String(rd(p, 'getState_PrimitiveId', 'primitiveId', '') || ('pad_' + pads_td.length));
  const net = String(rd(p, 'getState_Net', 'net', '') || '');
  const x = readNum(rd(p, 'getState_X', 'x', null));
  const y = readNum(rd(p, 'getState_Y', 'y', null));
  const layer = readNum(rd(p, 'getState_Layer', 'layer', 1));
  const hole = rd(p, 'getState_Hole', 'hole', null);
  const hDia = (hole && typeof hole.diameter === 'number') ? hole.diameter : (Array.isArray(hole) && typeof hole[1] === 'number' ? hole[1] : 0);
  const locked = !!rd(p, 'getState_PrimitiveLock', 'primitiveLock', false);
  const rot = readNum(rd(p, 'getState_Rotation', 'rotation', 0)) || 0;
  const padShape = rd(p, 'getState_Pad', 'pad', null);
  let pw = readNum(rd(p, 'getState_Width', 'width', null)), ph = readNum(rd(p, 'getState_Height', 'height', null)), shape = '';
  if (Array.isArray(padShape) && padShape.length >= 2) {
    shape = String(padShape[0] || '').toUpperCase();
    if (shape === 'NGON' && typeof padShape[1] === 'number') {
      pw = padShape[1]; ph = padShape[1];
    } else if (padShape.length >= 3 && typeof padShape[1] === 'number' && typeof padShape[2] === 'number') {
      if (shape === 'ELLIPSE' && hDia > 0 && (padShape[1] < hDia || padShape[2] < hDia)) {
        const dMax = Math.max(padShape[1], padShape[2]);
        pw = dMax; ph = dMax;
      } else {
        pw = padShape[1]; ph = padShape[2];
      }
    }
  }
  if (hDia > 0) {
    holes.push({ id, kind: 'pad_hole', net, x, y, hole_dia_mil: hDia, outer_dia_mil: null, locked });
  }
  if (x !== null && y !== null) {
    const isTh = (hDia > 0) || (layer === 12);
    const padEntry = { id, net, x, y, layer, is_th: isTh, width_mil: pw, height_mil: ph,
      rotation: rot, shape, pad_number: rd(p,'getState_PadNumber','padNumber',null) };
    pad_centers.push(padEntry);
    padById.set(id, padEntry);
    pads_td.push({ id, net, pad_number: rd(p,'getState_PadNumber','padNumber',null), plated: rd(p,'getState_Metallization','metallization',null), hole_shape: hole, layer: layer || 1, x, y, w: pw || 0, h: ph || 0, rotation: rot, shape, hole: hDia, is_th: isTh });
  }
}

if (eda.pcb_PrimitiveHole && typeof eda.pcb_PrimitiveHole.getAll === 'function') {
  const npths = (await eda.pcb_PrimitiveHole.getAll()) || [];
  for (const h of npths) {
    const id = String(rd(h, 'getState_PrimitiveId', 'primitiveId', '') || ('hole_' + holes.length));
    const x = readNum(rd(h, 'getState_X', 'x', null));
    const y = readNum(rd(h, 'getState_Y', 'y', null));
    const rawDia = rd(h, 'getState_Diameter', 'diameter', null) ?? rd(h, 'getState_HoleDiameter', 'holeDiameter', null);
    const hDia = readNum(rawDia);
    if (!hDia) continue;
    const locked = !!rd(h, 'getState_PrimitiveLock', 'primitiveLock', false);
    holes.push({ id, kind: 'hole', net: '', x, y, hole_dia_mil: hDia, outer_dia_mil: null, locked });
  }
}

const tracks = [];
const lines_td = [];
const rawLines = (await eda.pcb_PrimitiveLine.getAll()) || [];
for (const l of rawLines) {
  const layer = readNum(rd(l, 'getState_Layer', 'layer', null));
  if (layer !== 1 && layer !== 2 && !(layer >= 15 && layer <= 44)) continue;
  const id = String(rd(l, 'getState_PrimitiveId', 'primitiveId', '') || ('L_' + tracks.length));
  const net = String(rd(l, 'getState_Net', 'net', '') || '');
  const w = Number(rd(l, 'getState_LineWidth', 'lineWidth', 0) || 0);
  const x1 = Number(rd(l, 'getState_StartX', 'startX', NaN));
  const y1 = Number(rd(l, 'getState_StartY', 'startY', NaN));
  const x2 = Number(rd(l, 'getState_EndX', 'endX', NaN));
  const y2 = Number(rd(l, 'getState_EndY', 'endY', NaN));
  tracks.push({ id, net, layer: Number(layer), width_mil: w, x1, y1, x2, y2 });
  lines_td.push({ id, net, layer: Number(layer), w, x1, y1, x2, y2 });
}

const polylines = [];
if (eda.pcb_PrimitivePolyline && typeof eda.pcb_PrimitivePolyline.getAll === 'function') {
  const pls = (await eda.pcb_PrimitivePolyline.getAll()) || [];
  for (const pl of pls) {
    const layer = readNum(rd(pl, 'getState_Layer', 'layer', null));
    if (layer !== 1 && layer !== 2 && !(layer >= 15 && layer <= 44)) continue;
    const poly = rd(pl, 'getState_Polygon', 'polygon', null);
    const raw = poly && typeof poly.getSource === 'function' ? poly.getSource() : (Array.isArray(poly) ? poly : null);
    if (!Array.isArray(raw)) continue;
    polylines.push({
      id: String(rd(pl, 'getState_PrimitiveId', 'primitiveId', '') || ('P_' + polylines.length)),
      net: String(rd(pl, 'getState_Net', 'net', '') || ''),
      layer: Number(layer),
      width_mil: Number(rd(pl, 'getState_LineWidth', 'lineWidth', 0) || 0),
      raw_polygon: raw
    });
  }
}

const arc_endpoints = [];
if (eda.pcb_PrimitiveArc && typeof eda.pcb_PrimitiveArc.getAll === 'function') {
  try {
    const arcs = (await eda.pcb_PrimitiveArc.getAll()) || [];
    for (const a of arcs) {
      const layer = readNum(rd(a, 'getState_Layer', 'layer', null));
      if (layer !== 1 && layer !== 2 && !(layer >= 15 && layer <= 44)) continue;
      const net = String(rd(a, 'getState_Net', 'net', '') || '');
      const sx = readNum(rd(a, 'getState_StartX', 'startX', null));
      const sy = readNum(rd(a, 'getState_StartY', 'startY', null));
      const ex = readNum(rd(a, 'getState_EndX', 'endX', null));
      const ey = readNum(rd(a, 'getState_EndY', 'endY', null));
      if (sx !== null && sy !== null) arc_endpoints.push({ net, layer: Number(layer), x: sx, y: sy });
      if (ex !== null && ey !== null) arc_endpoints.push({ net, layer: Number(layer), x: ex, y: ey });
    }
  } catch (e) {}
}

const pours = [];
if (eda.pcb_PrimitivePour && typeof eda.pcb_PrimitivePour.getAll === 'function') {
  try {
    const rawPours = (await eda.pcb_PrimitivePour.getAll()) || [];
    for (const pr of rawPours) {
      const layer = readNum(rd(pr, 'getState_Layer', 'layer', null));
      if (layer !== 1 && layer !== 2 && !(layer >= 15 && layer <= 44)) continue;
      const net = String(rd(pr, 'getState_Net', 'net', '') || '');
      const id = String(rd(pr, 'getState_PrimitiveId', 'primitiveId', '') || ('POUR_' + pours.length));
      const cp = (typeof pr.getState_ComplexPolygon === 'function' ? pr.getState_ComplexPolygon() : pr.complexPolygon);
      const outline = (cp && typeof cp.getSource === 'function') ? cp.getSource() : (Array.isArray(cp) ? cp : null);
      if (net) pours.push({ id, net, layer: Number(layer), outline });
    }
  } catch (e) {}
}

const fill_centers = [];
if (eda.pcb_PrimitiveFill && typeof eda.pcb_PrimitiveFill.getAll === 'function') {
  try {
    const rawFills = (await eda.pcb_PrimitiveFill.getAll()) || [];
    for (const fl of rawFills) {
      const layer = readNum(rd(fl, 'getState_Layer', 'layer', null));
      if (layer !== 1 && layer !== 2 && !(layer >= 15 && layer <= 44)) continue;
      const net = String(rd(fl, 'getState_Net', 'net', '') || '');
      const poly = rd(fl, 'getState_ComplexPolygon', 'complexPolygon', null);
      const src = poly && typeof poly.getSource === 'function' ? poly.getSource() : (Array.isArray(poly) ? poly : null);
      if (Array.isArray(src) && src.length >= 2 && typeof src[0] === 'number' && typeof src[1] === 'number') {
        const nums = src.filter(v => typeof v === 'number' && Number.isFinite(v));
        const fxs = [], fys = [];
        for (let i = 0; i + 1 < nums.length; i += 2) { fxs.push(nums[i]); fys.push(nums[i + 1]); }
        const rec = { net, layer: Number(layer), x: src[0], y: src[1] };
        if (fxs.length >= 2) rec.bbox = [Math.min(...fxs), Math.min(...fys), Math.max(...fxs), Math.max(...fys)];
        fill_centers.push(rec);
      }
    }
  } catch (e) {}
}

const regions = [];
const prohibit_regions = [];
if (eda.pcb_PrimitiveRegion && typeof eda.pcb_PrimitiveRegion.getAll === 'function') {
  try {
    const rawRegs = (await eda.pcb_PrimitiveRegion.getAll()) || [];
    for (const rg of rawRegs) {
      const rtRaw = rd(rg, 'getState_RuleType', 'ruleType', []);
      const rt = Array.isArray(rtRaw) ? rtRaw : [];
      const cp = rd(rg, 'getState_ComplexPolygon', 'complexPolygon', null);
      const poly = cp && typeof cp.getSource === 'function' ? cp.getSource() : (Array.isArray(cp) ? cp : null);
      if (!Array.isArray(poly) || poly.length < 4) continue;
      const rec = {
        id: String(rd(rg, 'getState_PrimitiveId', 'primitiveId', '') || ''),
        layer: Number(rd(rg, 'getState_Layer', 'layer', 12) || 12),
        ruleType: rt,
        name: String(rd(rg, 'getState_Name', 'name', '') || ''),
        poly
      };
      prohibit_regions.push(rec);
      if (rt.includes(6)) {
        regions.push({ id: rec.id, layer: rec.layer, ruleType: rec.ruleType, poly: rec.poly });
      }
    }
  } catch (e) {}
}

const components = [];
const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
for (const c of comps) {
  const ref = String(rd(c, 'getState_Designator', 'designator', '') || '').trim();
  const id = rd(c, 'getState_PrimitiveId', 'primitiveId', null);
  const x = readNum(rd(c, 'getState_X', 'x', null));
  const y = readNum(rd(c, 'getState_Y', 'y', null));
  const layer = readNum(rd(c, 'getState_Layer', 'layer', null));
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  let pMinX = Infinity, pMinY = Infinity, pMaxX = -Infinity, pMaxY = -Infinity;
  if (id && eda.pcb_Primitive && typeof eda.pcb_Primitive.getPrimitivesBBox === 'function') {
    try {
      const b = await eda.pcb_Primitive.getPrimitivesBBox([id]);
      if (b && typeof b.minX === 'number' && typeof b.maxX === 'number') {
        minX = Math.min(minX, b.minX); minY = Math.min(minY, b.minY);
        maxX = Math.max(maxX, b.maxX); maxY = Math.max(maxY, b.maxY);
      }
    } catch (e) {}
    try {
      const pins = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id)) || [];
      for (const p of pins) {
        const pid = rd(p, 'getState_PrimitiveId', 'primitiveId', null);
        if (!pid) continue;
        const matchedPad = padById.get(String(pid));
        if (matchedPad && ref) matchedPad.ref = ref;
        const pb = await eda.pcb_Primitive.getPrimitivesBBox([pid]);
        if (pb && typeof pb.minX === 'number' && typeof pb.maxX === 'number') {
          minX = Math.min(minX, pb.minX); minY = Math.min(minY, pb.minY);
          maxX = Math.max(maxX, pb.maxX); maxY = Math.max(maxY, pb.maxY);
          pMinX = Math.min(pMinX, pb.minX); pMinY = Math.min(pMinY, pb.minY);
          pMaxX = Math.max(pMaxX, pb.maxX); pMaxY = Math.max(pMaxY, pb.maxY);
        }
      }
    } catch (e) {}
  }
  const bbox = Number.isFinite(minX) ? [minX, minY, maxX, maxY] : null;
  const pad_bbox = Number.isFinite(pMinX) ? [pMinX, pMinY, pMaxX, pMaxY] : null;
  if (ref && x !== null && y !== null) {
    components.push({ ref, x, y, bbox, pad_bbox, layer });
  }
}

let board_circle = null;
let bMinX = Infinity, bMinY = Infinity, bMaxX = -Infinity, bMaxY = -Infinity;
try {
  if (eda.pcb_PrimitivePolyline && typeof eda.pcb_PrimitivePolyline.getAll === 'function') {
    const pls11 = (await eda.pcb_PrimitivePolyline.getAll()) || [];
    for (const pl of pls11) {
      const lyr = readNum(rd(pl, 'getState_Layer', 'layer', null));
      if (lyr !== 11) continue;
      const pid = rd(pl, 'getState_PrimitiveId', 'primitiveId', null);
      const poly = rd(pl, 'getState_Polygon', 'polygon', null);
      const raw = poly && poly.polygon ? poly.polygon : (poly && typeof poly.getSource === 'function' ? poly.getSource() : poly);
      if (Array.isArray(raw) && raw.length >= 4 && raw[0] === 'CIRCLE' && typeof raw[1] === 'number' && typeof raw[2] === 'number' && typeof raw[3] === 'number') {
        board_circle = { cx: raw[1], cy: raw[2], r: raw[3] };
      }
      if (pid && eda.pcb_Primitive && typeof eda.pcb_Primitive.getPrimitivesBBox === 'function') {
        const b = await eda.pcb_Primitive.getPrimitivesBBox([pid]);
        if (b && typeof b.minX === 'number') {
          bMinX = Math.min(bMinX, b.minX); bMinY = Math.min(bMinY, b.minY);
          bMaxX = Math.max(bMaxX, b.maxX); bMaxY = Math.max(bMaxY, b.maxY);
        }
      }
    }
  }
  for (const ln of rawLines) {
    const lyr = readNum(rd(ln, 'getState_Layer', 'layer', null));
    if (lyr !== 11) continue;
    const sx = readNum(rd(ln, 'getState_StartX', 'startX', null));
    const sy = readNum(rd(ln, 'getState_StartY', 'startY', null));
    const ex = readNum(rd(ln, 'getState_EndX', 'endX', null));
    const ey = readNum(rd(ln, 'getState_EndY', 'endY', null));
    if (sx !== null && ex !== null && sy !== null && ey !== null) {
      bMinX = Math.min(bMinX, sx, ex); bMaxX = Math.max(bMaxX, sx, ex);
      bMinY = Math.min(bMinY, sy, ey); bMaxY = Math.max(bMaxY, sy, ey);
    }
  }
} catch (e) {}
const board_bbox = Number.isFinite(bMinX) ? [bMinX, bMinY, bMaxX, bMaxY] : null;

const silk_attrs = [];
if (eda.pcb_PrimitiveAttribute && typeof eda.pcb_PrimitiveAttribute.getAll === 'function') {
  try {
    const rawAttrs = (await eda.pcb_PrimitiveAttribute.getAll()) || [];
    for (const a of rawAttrs) {
      const key = String(rd(a, 'getState_Key', 'key', '') || '');
      if (key !== 'Designator') continue;
      const show = (typeof a.getState_ShowValue === 'function') ? !!a.getState_ShowValue()
        : ((typeof a.getState_ValueVisible === 'function') ? !!a.getState_ValueVisible() : true);
      if (!show) continue;
      const id = String(rd(a, 'getState_PrimitiveId', 'primitiveId', '') || '');
      let bbox = null;
      if (id && eda.pcb_Primitive && typeof eda.pcb_Primitive.getPrimitivesBBox === 'function') {
        try {
          const b = await eda.pcb_Primitive.getPrimitivesBBox([id]);
          if (b && typeof b.minX === 'number' && typeof b.maxX === 'number') {
            bbox = [b.minX, b.minY, b.maxX, b.maxY];
          }
        } catch (e) {}
      }
      if (bbox && (bbox[2] <= bbox[0] || bbox[3] <= bbox[1])) continue;
      silk_attrs.push({
        id,
        val: String(rd(a, 'getState_Value', 'value', '') || ''),
        layer: Number(rd(a, 'getState_Layer', 'layer', 3) || 3),
        x: readNum(rd(a, 'getState_X', 'x', null)),
        y: readNum(rd(a, 'getState_Y', 'y', null)),
        rotation: readNum(rd(a, 'getState_Rotation', 'rotation', 0)) || 0,
        font_size_mil: readNum(rd(a, 'getState_FontSize', 'fontSize', 0)) || 0,
        line_width_mil: readNum(rd(a, 'getState_LineWidth', 'lineWidth', 0)) || 0,
        bbox
      });
    }
  } catch (e) {}
}

const silk_strings = [];
if (eda.pcb_PrimitiveString && typeof eda.pcb_PrimitiveString.getAll === 'function') {
  try {
    const rawStrs = (await eda.pcb_PrimitiveString.getAll()) || [];
    for (const s of rawStrs) {
      const layer = Number(rd(s, 'getState_Layer', 'layer', 0) || 0);
      if (layer !== 3 && layer !== 4) continue;
      const id = String(rd(s, 'getState_PrimitiveId', 'primitiveId', '') || '');
      let bbox = null;
      if (id && eda.pcb_Primitive && typeof eda.pcb_Primitive.getPrimitivesBBox === 'function') {
        try {
          const b = await eda.pcb_Primitive.getPrimitivesBBox([id]);
          if (b && typeof b.minX === 'number' && typeof b.maxX === 'number') {
            bbox = [b.minX, b.minY, b.maxX, b.maxY];
          }
        } catch (e) {}
      }
      silk_strings.push({
        id,
        text: String(rd(s, 'getState_Text', 'text', '') || ''),
        layer,
        x: readNum(rd(s, 'getState_X', 'x', null)),
        y: readNum(rd(s, 'getState_Y', 'y', null)),
        rotation: readNum(rd(s, 'getState_Rotation', 'rotation', 0)) || 0,
        font_size_mil: readNum(rd(s, 'getState_FontSize', 'fontSize', 0)) || 0,
        line_width_mil: readNum(rd(s, 'getState_LineWidth', 'lineWidth', 0)) || 0,
        bbox
      });
    }
  } catch (e) {}
}

return {
  schema_version: 1,
  snapshot_kind: 'full_board',
  docType: d.documentType,
  uuid: d.uuid || null,
  unit: 'pcb_mil',
  complete_topology: true,
  holes,
  components,
  board_circle,
  board_bbox,
  tracks,
  lines: lines_td,
  polylines,
  pad_centers,
  pads: pads_td,
  via_centers,
  vias: vias_td,
  arc_endpoints,
  pours,
  fill_centers,
  regions,
  prohibit_regions,
  silk_attrs,
  silk_strings
};
"""


def _region_bbox(poly):
    """提取禁铺区多边形或 ['R', x, y, w, h, ...] 矩形的外接包围框 (x0, y0, x1, y1)。"""
    if not isinstance(poly, list) or not poly:
        return None
    flat = poly[0] if isinstance(poly[0], list) else poly
    if len(flat) >= 5 and flat[0] == "R" and all(isinstance(flat[k], (int, float)) for k in (1, 2, 3, 4)):
        rx, ry, rw, rh = float(flat[1]), float(flat[2]), float(flat[3]), float(flat[4])
        # EasyEDA 'R' 矩形 (x, y) 为左上角、高度向下为 rh
        return (min(rx, rx + rw), min(ry, ry - rh), max(rx, rx + rw), max(ry, ry - rh))
    xs, ys = [], []
    i = 0
    while i < len(flat):
        if isinstance(flat[i], (int, float)) and i + 1 < len(flat) and isinstance(flat[i + 1], (int, float)):
            xs.append(float(flat[i]))
            ys.append(float(flat[i + 1]))
            i += 2
        else:
            i += 1
    if len(xs) < 3:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def _is_main_gnd_net(net, pour_nets=None):
    """区分板级主地与机壳/屏蔽/隔离地（如 GND_EARTH / CGND / CHASSIS_GND / ISO_GND）。"""
    u = str(net or "").strip().upper()
    if not u:
        return False
    if pour_nets:
        return u in pour_nets
    if any(tok in u for tok in ("EARTH", "CHASSIS", "SHIELD", "CGND", "ISO", "FG", "PE_")):
        return False
    return _is_gnd_net(u)


def find_gnd_pads_in_prohibit_regions(board_data):
    """离线检查是否存在归属主地 GND 的焊盘落入历史 PROHIBIT COPPER 禁铺区内（PC-17）。"""
    regs = board_data.get("prohibit_regions") or board_data.get("regions") or []
    pads = board_data.get("pads") or board_data.get("pad_centers") or []
    pour_nets = {
        str(pr.get("net") or "").strip().upper()
        for pr in (board_data.get("pours") or [])
        if isinstance(pr, dict) and str(pr.get("net") or "").strip()
    } or None
    reg_boxes = []
    for rg in regs:
        if not isinstance(rg, dict):
            continue
        bb = _region_bbox(rg.get("poly") or rg.get("path"))
        if bb:
            reg_boxes.append((rg.get("id") or "", int(rg.get("layer") or 12), bb))
    hits = []
    for p in pads:
        if not isinstance(p, dict):
            continue
        net = str(p.get("net") or "").strip()
        if not _is_main_gnd_net(net, pour_nets=pour_nets):
            continue
        px, py = p.get("x"), p.get("y")
        if not isinstance(px, (int, float)) or not isinstance(py, (int, float)):
            continue
        ply = int(p.get("layer") or 12)
        for rid, rly, (x0, y0, x1, y1) in reg_boxes:
            if rly != 12 and ply != 12 and rly != ply:
                continue
            if x0 <= px <= x1 and y0 <= py <= y1:
                hits.append({
                    "code": "PCB.POUR.GND_PAD_IN_PROHIBIT_REGION",
                    "pad_id": p.get("id") or "",
                    "net": net,
                    "layer": ply,
                    "x": round(float(px), 2),
                    "y": round(float(py), 2),
                    "region_id": rid,
                    "region_layer": rly,
                })
    return hits


def load_placement_rules():
    data = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    cfg = data.get("pcb", {}).get("placement")
    if not isinstance(cfg, dict):
        raise ValueError("data/design-rules.json 缺少 pcb.placement 配置")
    required = (
        "check_component_overlap",
        "component_overlap_tol_mm",
        "min_component_clearance_warn_mm",
        "check_board_outline",
        "board_outline_out_tol_mm",
        "board_edge_warn_mm",
    )
    missing = [k for k in required if k not in cfg]
    if missing:
        raise ValueError(f"data/design-rules.json 的 pcb.placement 缺少字段：{missing}")
    return cfg


def load_routing_rules():
    data = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    cfg = data.get("pcb", {}).get("routing")
    if not isinstance(cfg, dict):
        raise ValueError("data/design-rules.json 缺少 pcb.routing 配置")
    required = (
        "acute_angle_max_deg",
        "right_angle_min_deg",
        "right_angle_max_deg",
        "orientation_tol_deg",
        "orientation_min_len_mil",
        "max_45_chamfer_len_mm",
        "max_signal_via_to_gnd_mm",
        "bottom_ref_layer_max_trace_mm",
        "max_signal_net_vias",
        "concentric_via_tol_mm",
        "thermal_epad_min_dim_mm",
        "thermal_epad_topo_min_dim_mm",
        "thermal_epad_topo_max_dist_mm",
        "thermal_epad_topo_min_surrounding_pads",
        "thermal_epad_topo_max_pin_ratio",
        "thermal_epad_topo_max_area_ratio",
        "pad_exit_min_clear_margin_mm",
        "min_segment_length_mil",
        "endpoint_snap_tol_mil",
        "mechanical_hole_min_drill_mm",
        "mechanical_hole_pos_tol_mil",
        "mechanical_hole_dia_tol_mil",
        "power_width_tol_mm",
        "power_via_cluster_radius_mm",
        "power_via_min_drill_mm",
        "pad_micro_stub_max_len_mil",
    )
    missing = [k for k in required if k not in cfg]
    if missing:
        raise ValueError(f"data/design-rules.json 的 pcb.routing 缺少字段：{missing}")
    return cfg


def load_silkscreen_rules():
    data = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    cfg = data.get("pcb", {}).get("silkscreen")
    if not isinstance(cfg, dict):
        raise ValueError("data/design-rules.json 缺少 pcb.silkscreen 配置")
    required = (
        "allowed_designator_rotations_deg",
        "min_silk_line_width_mil",
        "min_silk_font_size_mil",
        "min_silk_overlap_mil",
        "default_pad_half_mil",
        "connector_ref_prefixes",
    )
    missing = [k for k in required if k not in cfg]
    if missing:
        raise ValueError(f"data/design-rules.json 的 pcb.silkscreen 缺少字段：{missing}")
    return cfg


def _is_num(v):
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v)


def _hole_dia_mil(h):
    if _is_num(h.get("hole_dia_mil")):
        return float(h["hole_dia_mil"])
    if _is_num(h.get("hole_dia_mm")):
        return float(h["hole_dia_mm"]) * MIL_PER_MM
    return None


def extract_protected_holes(raw_data, cfg):
    """从原始孔列表筛选受保护的机械/定位孔白名单。"""
    if not isinstance(raw_data, dict) or not isinstance(raw_data.get("holes"), list):
        raise ValueError("输入缺少 holes 数组")
    min_drill_mil = float(cfg["mechanical_hole_min_drill_mm"]) * MIL_PER_MM
    protected = []
    for idx, h in enumerate(raw_data["holes"]):
        if not isinstance(h, dict):
            raise ValueError(f"holes[{idx}] 不是对象")
        x, y = h.get("x"), h.get("y")
        dia = _hole_dia_mil(h)
        if not (_is_num(x) and _is_num(y) and dia is not None and dia > 0.0):
            raise ValueError(f"holes[{idx}] 缺少有效 x/y/孔径")
        net = str(h.get("net") or "").strip()
        locked = bool(h.get("locked", False))
        kind = str(h.get("kind") or "via")
        is_mech = locked or kind in ("mounting_hole", "hole") or (net == "" and dia >= min_drill_mil)
        if is_mech:
            protected.append({
                "id": str(h.get("id") or f"hole_{idx}"),
                "kind": kind,
                "net": net,
                "x": round(float(x), 4),
                "y": round(float(y), 4),
                "hole_dia_mil": round(dia, 4),
                "hole_dia_mm": round(dia * 0.0254, 4),
                "locked": locked,
            })
    protected.sort(key=lambda item: (item["x"], item["y"], item["hole_dia_mil"], item["id"]))
    return {
        "schema_version": 1,
        "unit": "pcb_mil",
        "min_drill_mm": float(cfg["mechanical_hole_min_drill_mm"]),
        "hole_count": len(protected),
        "holes": protected,
    }


def verify_holes(baseline, current, cfg):
    """核对当前 PCB 与基线快照中的受保护机械孔是否 100% 保持一致。"""
    if not isinstance(baseline, dict) or not isinstance(baseline.get("holes"), list):
        raise ValueError("基线快照缺少 holes 数组")
    if not isinstance(current, dict) or not isinstance(current.get("holes"), list):
        raise ValueError("当前数据缺少 holes 数组")
    pos_tol = float(cfg["mechanical_hole_pos_tol_mil"])
    dia_tol = float(cfg["mechanical_hole_dia_tol_mil"])

    cur_holes = []
    for idx, h in enumerate(current["holes"]):
        if not isinstance(h, dict):
            raise ValueError(f"current.holes[{idx}] 不是对象")
        x, y, dia = h.get("x"), h.get("y"), _hole_dia_mil(h)
        if not (_is_num(x) and _is_num(y) and dia is not None):
            raise ValueError(f"current.holes[{idx}] 缺少有效坐标或孔径")
        cur_holes.append({
            "id": str(h.get("id") or f"cur_{idx}"),
            "kind": str(h["kind"]) if "kind" in h and h["kind"] is not None else None,
            "x": float(x),
            "y": float(y),
            "hole_dia_mil": float(dia),
            "locked": bool(h.get("locked", False)),
            "net": str(h.get("net") or "").strip(),
        })

    used = set()
    issues = []
    matched = 0
    for bh in baseline["holes"]:
        bx, by, bdia = float(bh["x"]), float(bh["y"]), _hole_dia_mil(bh)
        if bdia is None:
            raise ValueError(f"基线孔 {bh.get('id')} 缺少孔径")
        best_i, best_d = None, None
        for i, ch in enumerate(cur_holes):
            if i in used:
                continue
            dist = math.hypot(ch["x"] - bx, ch["y"] - by)
            if best_d is None or dist < best_d:
                best_d, best_i = dist, i
        if best_i is None or best_d > pos_tol:
            detail = (
                f"基线机械孔 {bh.get('id')} ({bx:.2f},{by:.2f}) mil 孔径 {bdia * 0.0254:.2f}mm 丢失或偏移超差"
                + (f"（最近孔距 {best_d:.2f}mil > 容差 {pos_tol}mil）" if best_d is not None else "（当前板上无孔）")
            )
            issues.append({"severity": "BLOCK", "code": "PCB.MECH.HOLE_MISSING", "id": bh.get("id"), "detail": detail})
            continue
        used.add(best_i)
        ch = cur_holes[best_i]
        ok_this = True
        if abs(ch["hole_dia_mil"] - bdia) > dia_tol:
            ok_this = False
            issues.append({
                "severity": "BLOCK",
                "code": "PCB.MECH.HOLE_RESIZED",
                "id": bh.get("id"),
                "detail": f"机械孔 {bh.get('id')} 孔径变化：{bdia:.2f}mil → {ch['hole_dia_mil']:.2f}mil（容差 {dia_tol}mil）",
            })
        if bh.get("locked") and not ch["locked"]:
            ok_this = False
            issues.append({
                "severity": "BLOCK",
                "code": "PCB.MECH.HOLE_UNLOCKED",
                "id": bh.get("id"),
                "detail": f"原锁定机械孔 {bh.get('id')} ({bx:.2f},{by:.2f}) mil 已被解锁",
            })
        bnet = str(bh.get("net") or "").strip()
        if ch["net"] != bnet:
            ok_this = False
            issues.append({
                "severity": "BLOCK",
                "code": "PCB.MECH.HOLE_NET_CHANGED",
                "id": bh.get("id"),
                "detail": f"机械孔 {bh.get('id')} 网络属性变化：{bnet or '(无网络)'} → {ch['net'] or '(无网络)'}",
            })
        bkind = bh.get("kind")
        if bkind and ch["kind"] and ch["kind"] != bkind:
            ok_this = False
            issues.append({
                "severity": "BLOCK",
                "code": "PCB.MECH.HOLE_KIND_CHANGED",
                "id": bh.get("id"),
                "detail": f"机械孔 {bh.get('id')} 图元类型变化：{bkind} → {ch['kind']}",
            })
        if ok_this:
            matched += 1

    return {
        "overall": "BLOCK" if issues else "PASS",
        "baseline_count": len(baseline["holes"]),
        "matched_count": matched,
        "issue_count": len(issues),
        "issues": issues,
    }


def _expand_polyline(poly):
    """把 points=[[x,y],...] 或 EDA raw_polygon=[x1,y1,'L',x2,y2,...] 拆为直线段。"""
    pts = []
    if isinstance(poly.get("points"), list):
        for p in poly["points"]:
            if not (isinstance(p, list) and len(p) == 2 and _is_num(p[0]) and _is_num(p[1])):
                raise ValueError(f"polyline {poly.get('id')} 含非法坐标点")
            pts.append((float(p[0]), float(p[1])))
    elif isinstance(poly.get("raw_polygon"), list):
        raw = poly["raw_polygon"]
        i = 0
        # 仅解析直线段 'L'；遇到圆弧 'ARC' 时断开，避免把圆弧切向误判为折线拐角
        cur = []
        segs = []
        while i < len(raw):
            tok = raw[i]
            if _is_num(tok) and i + 1 < len(raw) and _is_num(raw[i + 1]):
                cur.append((float(tok), float(raw[i + 1])))
                i += 2
            elif tok == "L":
                i += 1
            elif tok == "ARC":
                for a, b in zip(cur, cur[1:]):
                    segs.append((a, b))
                cur = []
                # ARC 后跟 angle, endX, endY；跳过到终点作为新起点
                if i + 3 < len(raw) and _is_num(raw[i + 2]) and _is_num(raw[i + 3]):
                    cur.append((float(raw[i + 2]), float(raw[i + 3])))
                i += 4
            else:
                i += 1
        for a, b in zip(cur, cur[1:]):
            segs.append((a, b))
        return segs
    else:
        raise ValueError(f"polyline {poly.get('id')} 缺少 points 或 raw_polygon")
    return list(zip(pts, pts[1:]))


def _polyline_arc_endpoints(poly):
    """提取 raw_polygon 中 ARC 圆弧段的起止端点，防止圆弧接直线的节点被误判为悬空残线。"""
    raw = poly.get("raw_polygon")
    if not isinstance(raw, list):
        return []
    eps = []
    last_pt = None
    i = 0
    while i < len(raw):
        tok = raw[i]
        if _is_num(tok) and i + 1 < len(raw) and _is_num(raw[i + 1]):
            last_pt = (float(tok), float(raw[i + 1]))
            i += 2
        elif tok == "L":
            i += 1
        elif tok == "ARC":
            if last_pt is not None:
                eps.append(last_pt)
            if i + 3 < len(raw) and _is_num(raw[i + 2]) and _is_num(raw[i + 3]):
                end_pt = (float(raw[i + 2]), float(raw[i + 3]))
                eps.append(end_pt)
                last_pt = end_pt
            else:
                last_pt = None
            i += 4
        else:
            i += 1
    return eps


def check_routing_angles(data, cfg, exempt_nets=None, allow_right_angle=False, candidate_vias=None):
    """检查铜层走线稳定性与效率：零锐角、零 90° L 形直角、零任意角度斜线、零悬空残线，及长 45° 斜线/回流地孔/双层割地/过多过孔告警。

    exempt_nets: 可选网络名集合（如 RF 天线/异形铜皮网），豁免 NON_45_ANGLE 与 RIGHT_ANGLE（锐角<80°与悬空残线永不豁免）。
    allow_right_angle: True 时将低速/非高速板 RIGHT_ANGLE 降级为 WARN 而非 BLOCK。
    """
    exempt_set = {str(n).strip() for n in (exempt_nets or ()) if str(n).strip()}
    if not isinstance(data, dict):
        raise ValueError("布线输入必须为 JSON 对象")
    tracks = data.get("tracks", [])
    polylines = data.get("polylines", [])
    if not isinstance(tracks, list) or not isinstance(polylines, list):
        raise ValueError("tracks 与 polylines 必须为数组")
    if not tracks and not polylines:
        raise ValueError("缺少任何铜层走线（tracks/polylines 均为空），无法判定布线角度与走线形态")

    unit = data.get("unit", "pcb_mil")
    if unit not in ("pcb_mil", "mm"):
        raise ValueError(f"不支持的坐标单位：{unit}（仅支持 pcb_mil 或 mm）")
    coord_to_mm = 1.0 if unit == "mm" else 0.0254
    coord_to_mil = MIL_PER_MM if unit == "mm" else 1.0

    min_len = float(cfg["min_segment_length_mil"]) / coord_to_mil
    snap_tol = float(cfg["endpoint_snap_tol_mil"]) / coord_to_mil
    acute_max = float(cfg["acute_angle_max_deg"])
    ang_min = float(cfg["right_angle_min_deg"])
    ang_max = float(cfg["right_angle_max_deg"])
    orient_tol = float(cfg["orientation_tol_deg"])
    orient_min_len = float(cfg["orientation_min_len_mil"]) / coord_to_mil
    max_45_mm = float(cfg["max_45_chamfer_len_mm"])
    max_via_gnd_mm = float(cfg["max_signal_via_to_gnd_mm"])
    bottom_ref_max_mm = float(cfg["bottom_ref_layer_max_trace_mm"])
    max_sig_vias = int(cfg["max_signal_net_vias"])
    concentric_tol_mm = float(cfg["concentric_via_tol_mm"])
    epad_min_mm = float(cfg["thermal_epad_min_dim_mm"])
    epad_topo_min_mm = float(cfg["thermal_epad_topo_min_dim_mm"])
    epad_topo_max_dist_mm = float(cfg["thermal_epad_topo_max_dist_mm"])
    epad_topo_min_surr = int(cfg["thermal_epad_topo_min_surrounding_pads"])
    epad_topo_pin_ratio = float(cfg["thermal_epad_topo_max_pin_ratio"])
    epad_topo_area_ratio = float(cfg["thermal_epad_topo_max_area_ratio"])
    pad_exit_margin_mm = float(cfg["pad_exit_min_clear_margin_mm"])
    teardrop_max_w_mm = float(cfg["teardrop_fine_trace_max_mm"])
    teardrop_min_ratio = float(cfg["teardrop_min_pad_ratio"])
    check_pad_exit = bool(cfg.get("check_pad_corner_exit", True))
    pad_exit_sev = str(cfg.get("pad_corner_exit_severity") or "WARN").upper()
    if pad_exit_sev not in ("BLOCK", "WARN"):
        pad_exit_sev = "WARN"
    pad_exit_off_ratio = float(cfg["pad_exit_center_offset_ratio"])
    pad_exit_min_len = float(cfg["pad_exit_min_len_mil"]) / coord_to_mil
    check_pad_grazing = bool(cfg.get("check_pad_grazing", True))
    pad_grazing_sev = str(cfg.get("pad_grazing_severity") or "WARN").upper()
    if pad_grazing_sev not in ("BLOCK", "WARN"):
        pad_grazing_sev = "WARN"
    pad_grazing_min_depth = float(cfg.get("pad_grazing_min_depth_mil") or 0) / coord_to_mil
    raw_stub_max = cfg.get("pad_micro_stub_max_len_mil")
    stub_max = (float(raw_stub_max) / coord_to_mil) if _is_num(raw_stub_max) else None

    pad_pts = []
    pad_copper_boxes = []  # (px, py, hw_coord, hh_coord, cos_r, sin_r, pl, pnet) — 用于 DANGLING_STUB 识别埋入大焊盘/外扩焊盘内部的合法端点
    th_pad_targets = []  # (px, py, pnet, outer_mm)
    smd_pad_targets = []  # (px, py, pl, pnet, pw_mm, ph_mm)
    smd_pad_boxes = []  # (px, py, half_w_mm, half_h_mm, layer, net, pw_mm, ph_mm)
    gnd_return_pts = []
    for p in data.get("pad_centers", []) or []:
        if isinstance(p, dict) and _is_num(p.get("x")) and _is_num(p.get("y")):
            pnet = str(p["net"]).strip() if isinstance(p.get("net"), str) and p["net"].strip() else None
            px, py, pl = float(p["x"]), float(p["y"]), p.get("layer")
            is_th = bool(p.get("is_th")) or pl == 12
            pad_pts.append((px, py, pl, pnet))
            pw_mm, ph_mm = None, None
            if _is_num(p.get("width_mm")) and _is_num(p.get("height_mm")):
                pw_mm, ph_mm = float(p["width_mm"]), float(p["height_mm"])
            elif _is_num(p.get("width_mil")) and _is_num(p.get("height_mil")):
                pw_mm, ph_mm = float(p["width_mil"]) * 0.0254, float(p["height_mil"]) * 0.0254
            elif _is_num(p.get("w")) and _is_num(p.get("h")):
                pw_mm, ph_mm = float(p["w"]) * coord_to_mm, float(p["h"]) * coord_to_mm
            if pw_mm is not None and ph_mm is not None and pw_mm > 0 and ph_mm > 0:
                rot_rad = math.radians(float(p.get("rotation") or 0))
                pad_copper_boxes.append((
                    px, py, (pw_mm / coord_to_mm) / 2, (ph_mm / coord_to_mm) / 2,
                    math.cos(rot_rad), math.sin(rot_rad), 12 if is_th else pl, pnet,
                ))
            if is_th and pw_mm is not None and ph_mm is not None and pw_mm > 0.0 and ph_mm > 0.0:
                th_pad_targets.append((px, py, pnet or "", min(pw_mm, ph_mm)))
            if pnet and _is_gnd_net(pnet) and is_th:
                gnd_return_pts.append((px, py))
            if (not is_th) and pl in (1, 2):
                if pw_mm is not None and ph_mm is not None and pw_mm > 0.0 and ph_mm > 0.0:
                    rot = float(p.get("rotation") or 0) % 180
                    if 45 <= rot <= 135:
                        pw_mm, ph_mm = ph_mm, pw_mm
                    smd_pad_targets.append((px, py, pl, pnet or "", pw_mm, ph_mm))
    # 区分普通贴片焊盘与散热/接地中心焊盘(EPAD)：
    # 1) 大尺寸热焊盘（双边 >= thermal_epad_min_dim_mm）
    # 2) 紧凑 QFN/DFN/LQFP-EP 中心 EPAD（双边 >= thermal_epad_topo_min_dim_mm 且被四周/对侧更小外围焊盘包围）
    compact_epad_boxes = []  # (px, py, hw_mm, hh_mm, pl, pnet, pw_mm, ph_mm)
    for idx, (px, py, pl, pnet, pw_mm, ph_mm) in enumerate(smd_pad_targets):
        if pw_mm >= epad_min_mm and ph_mm >= epad_min_mm:
            continue
        is_topo_epad = False
        if pw_mm >= epad_topo_min_mm and ph_mm >= epad_topo_min_mm:
            hw_mm, hh_mm = pw_mm / 2, ph_mm / 2
            area_c = pw_mm * ph_mm
            max_c = max(pw_mm, ph_mm)
            sides = set()
            surr_cnt = 0
            for jdx, (ox, oy, opl, _onet, opw, oph) in enumerate(smd_pad_targets):
                if jdx == idx or opl != pl:
                    continue
                if not (max(opw, oph) < max_c * epad_topo_pin_ratio or (opw * oph) < area_c * epad_topo_area_ratio):
                    continue
                dx_mm = (ox - px) * coord_to_mm
                dy_mm = (oy - py) * coord_to_mm
                gap_x = max(abs(dx_mm) - (hw_mm + opw / 2), 0)
                gap_y = max(abs(dy_mm) - (hh_mm + oph / 2), 0)
                if math.hypot(gap_x, gap_y) > epad_topo_max_dist_mm:
                    continue
                if abs(dx_mm) < hw_mm and abs(dy_mm) < hh_mm:
                    continue
                surr_cnt += 1
                if dx_mm > hw_mm:
                    sides.add("+X")
                elif dx_mm < -hw_mm:
                    sides.add("-X")
                if dy_mm > hh_mm:
                    sides.add("+Y")
                elif dy_mm < -hh_mm:
                    sides.add("-Y")
            has_opposite = ("+X" in sides and "-X" in sides) or ("+Y" in sides and "-Y" in sides)
            if has_opposite and surr_cnt >= epad_topo_min_surr:
                is_topo_epad = True
        if is_topo_epad:
            compact_epad_boxes.append((px, py, pw_mm / 2, ph_mm / 2, pl, pnet, pw_mm, ph_mm))
        else:
            smd_pad_boxes.append((px, py, pw_mm / 2, ph_mm / 2, pl, pnet, pw_mm, ph_mm))
    via_pts = []
    via_meta = []  # (vx, vy, vnet, hole_mm)
    for v in data.get("via_centers", []) or []:
        if isinstance(v, dict) and _is_num(v.get("x")) and _is_num(v.get("y")):
            vnet = str(v["net"]).strip() if isinstance(v.get("net"), str) and v["net"].strip() else None
            vx, vy = float(v["x"]), float(v["y"])
            vdia_mm = None
            if _is_num(v.get("hole_dia_mm")) and float(v["hole_dia_mm"]) > 0.0:
                vdia_mm = float(v["hole_dia_mm"])
            elif _is_num(v.get("hole_dia_mil")) and float(v["hole_dia_mil"]) > 0.0:
                vdia_mm = float(v["hole_dia_mil"]) * 0.0254
            via_pts.append((vx, vy, vnet))
            via_meta.append((vx, vy, vnet or "", vdia_mm))
            if vnet and _is_gnd_net(vnet):
                gnd_return_pts.append((vx, vy))

    arc_eps = defaultdict(list)  # (net, layer) -> [(x, y)]
    for aep in data.get("arc_endpoints", []) or []:
        if isinstance(aep, dict) and _is_num(aep.get("x")) and _is_num(aep.get("y")) and isinstance(aep.get("layer"), int):
            arc_eps[(str(aep.get("net") or "").strip(), int(aep["layer"]))].append((float(aep["x"]), float(aep["y"])))

    pour_set = set()
    has_bottom_gnd_pour = False
    has_inner_layer = False
    for pr in data.get("pours", []) or []:
        if isinstance(pr, dict) and isinstance(pr.get("layer"), int):
            pr_layer = int(pr["layer"])
            pr_net = str(pr.get("net") or "").strip()
            if 15 <= pr_layer <= 44:
                has_inner_layer = True
            if pr_net:
                pour_set.add((pr_net, pr_layer))
                if pr_layer == 2 and _is_gnd_net(pr_net):
                    has_bottom_gnd_pour = True

    # 按 (net, layer) 归组
    groups = defaultdict(list)
    seg_total = 0

    def add_seg(net, layer, tid, x1, y1, x2, y2):
        nonlocal seg_total, has_inner_layer
        il = int(layer)
        if 15 <= il <= 44:
            has_inner_layer = True
        if math.hypot(x2 - x1, y2 - y1) < min_len:
            return
        groups[(str(net).strip(), il)].append((tid, (float(x1), float(y1)), (float(x2), float(y2))))
        seg_total += 1

    for idx, t in enumerate(tracks):
        if not isinstance(t, dict):
            raise ValueError(f"tracks[{idx}] 不是对象")
        vals = (t.get("x1"), t.get("y1"), t.get("x2"), t.get("y2"))
        if not all(_is_num(v) for v in vals) or not isinstance(t.get("layer"), int):
            raise ValueError(f"tracks[{idx}] 缺少有效坐标或整数 layer")
        add_seg(t.get("net") or "", t["layer"], str(t.get("id") or f"T_{idx}"), *vals)

    escape_tracks = list(tracks)
    for idx, pl in enumerate(polylines):
        if not isinstance(pl, dict) or not isinstance(pl.get("layer"), int):
            raise ValueError(f"polylines[{idx}] 缺少对象结构或整数 layer")
        pid = str(pl.get("id") or f"P_{idx}")
        pnet = str(pl.get("net") or "").strip()
        for ep in _polyline_arc_endpoints(pl):
            arc_eps[(pnet, int(pl["layer"]))].append(ep)
        for si, (a, b) in enumerate(_expand_polyline(pl)):
            add_seg(pnet, pl["layer"], f"{pid}#{si}", a[0], a[1], b[0], b[1])
            escape_tracks.append(dict(pl, id=f"{pid}#{si}", x1=a[0], y1=a[1], x2=b[0], y2=b[1]))

    violations = []
    warnings = []

    def _sev(key, default_sev):
        s = str(cfg.get(key) or default_sev).upper()
        return s if s in ("BLOCK", "WARN") else default_sev

    right_sev = "WARN" if allow_right_angle else _sev("right_angle_severity", "BLOCK")
    forbid_non_45 = bool(cfg.get("forbid_non_45_angles", True))
    non_45_sev = _sev("non_45_angle_severity", "BLOCK")
    forbid_long_45 = bool(cfg.get("forbid_long_45_diagonals", True))
    long_45_sev = _sev("long_45_diagonal_severity", "WARN")
    check_dangling = bool(cfg.get("check_dangling_stubs", True))
    dangling_sev = _sev("dangling_stub_severity", "BLOCK")
    check_via_ret = bool(cfg.get("check_via_return_gnd", True))
    via_ret_sev = _sev("via_return_gnd_severity", "WARN")
    check_ref_cut = bool(cfg.get("check_ref_plane_cut", True))
    ref_cut_sev = _sev("ref_plane_cut_severity", "WARN")
    check_exc_vias = bool(cfg.get("check_excessive_vias", True))
    exc_vias_sev = _sev("excessive_vias_severity", "WARN")
    check_concentric = bool(cfg.get("check_concentric_vias", True))
    concentric_sev = _sev("concentric_via_severity", "WARN")
    check_via_smd = bool(cfg.get("check_via_in_smd_pad", True))
    via_smd_sev = _sev("via_in_smd_pad_severity", "WARN")
    check_teardrop = bool(cfg.get("check_teardrop_recommended", True))
    teardrop_sev = _sev("teardrop_recommended_severity", "WARN")
    complete_topo = bool(data.get("complete_topology", False))

    def _emit(sev, rec):
        rec["severity"] = sev
        if sev == "BLOCK":
            violations.append(rec)
        else:
            warnings.append(rec)

    for (net, layer), segs in sorted(groups.items()):
        # 用 snap_tol 聚类端点，并拆分“端点落在另一条同网同层线段内部”的中段 T 接交点，防止 45° 斜线中段 T 接锐角漏报
        nodes = []  # [(x, y)]
        adj = defaultdict(list)  # node_idx -> [(other_node_idx, tid, vx, vy)]

        def get_node(pt):
            for ni, (nx, ny) in enumerate(nodes):
                if math.hypot(pt[0] - nx, pt[1] - ny) <= snap_tol:
                    return ni
            nodes.append(pt)
            return len(nodes) - 1

        split_pts = defaultdict(list)
        for i, (_tid_i, a1, a2) in enumerate(segs):
            dx, dy = a2[0] - a1[0], a2[1] - a1[1]
            l2 = dx * dx + dy * dy
            if l2 <= 0.0:
                continue
            seg_len_i = math.sqrt(l2)
            for j, (_tid_j, b1, b2) in enumerate(segs):
                if i == j:
                    continue
                for pt in (b1, b2):
                    if math.hypot(pt[0] - a1[0], pt[1] - a1[1]) <= snap_tol or math.hypot(pt[0] - a2[0], pt[1] - a2[1]) <= snap_tol:
                        continue
                    t = ((pt[0] - a1[0]) * dx + (pt[1] - a1[1]) * dy) / l2
                    if t <= 0.0 or t >= 1.0:
                        continue
                    px, py = a1[0] + t * dx, a1[1] + t * dy
                    if math.hypot(pt[0] - px, pt[1] - py) <= snap_tol and t * seg_len_i >= min_len and (1.0 - t) * seg_len_i >= min_len:
                        split_pts[i].append((t, (px, py)))

        for i, (tid, p1, p2) in enumerate(segs):
            mids = split_pts.get(i)
            if not mids:
                u, v = get_node(p1), get_node(p2)
                if u == v:
                    continue
                adj[u].append((v, tid, p2[0] - p1[0], p2[1] - p1[1]))
                adj[v].append((u, tid, p1[0] - p2[0], p1[1] - p2[1]))
            else:
                chain = [p1] + [pt for _t, pt in sorted(mids, key=lambda x: x[0])] + [p2]
                for k in range(len(chain) - 1):
                    q1, q2 = chain[k], chain[k + 1]
                    if math.hypot(q2[0] - q1[0], q2[1] - q1[1]) < min_len:
                        continue
                    u, v = get_node(q1), get_node(q2)
                    if u == v:
                        continue
                    adj[u].append((v, tid, q2[0] - q1[0], q2[1] - q1[1]))
                    adj[v].append((u, tid, q1[0] - q2[0], q1[1] - q2[1]))

        def _is_on_pad(px0, py0):
            return any(
                math.hypot(px0 - px, py0 - py) <= snap_tol
                and (pl is None or pl in (layer, 12))
                and (pn is None or pn == net)
                for px, py, pl, pn in pad_pts
            )

        def _is_inside_pad_copper(px0, py0):
            """端点已落入同网同层/通孔焊盘真实铜皮包络内（如大焊盘或跨封装放大焊盘），不属盘外开路残桩。"""
            for px, py, hw_c, hh_c, cr, sr, pl, pn in pad_copper_boxes:
                if (pl is not None and pl not in (layer, 12)) or (pn is not None and pn != net):
                    continue
                dx, dy = px0 - px, py0 - py
                # 快速外接圆预过滤
                if dx * dx + dy * dy > (hw_c + hh_c + snap_tol) ** 2:
                    continue
                lx = dx * cr + dy * sr
                ly = -dx * sr + dy * cr
                if abs(lx) <= hw_c + snap_tol and abs(ly) <= hh_c + snap_tol:
                    return True
            return False

        def _is_on_via(px0, py0):
            return any(
                math.hypot(px0 - vx, py0 - vy) <= snap_tol and (vn is None or vn == net)
                for vx, vy, vn in via_pts
            )

        layer_arc_eps = arc_eps.get((net, layer), [])

        def _is_on_arc_ep(px0, py0):
            return any(math.hypot(px0 - ax, py0 - ay) <= snap_tol for ax, ay in layer_arc_eps)

        layer_fill_boxes = [
            fc["bbox"] for fc in (data.get("fill_centers") or [])
            if isinstance(fc, dict) and str(fc.get("net") or "").strip() == net
            and fc.get("layer") == layer and isinstance(fc.get("bbox"), (list, tuple)) and len(fc["bbox"]) == 4
        ]

        def _is_inside_fill(px0, py0):
            return any(
                (b[0] - snap_tol) <= px0 <= (b[2] + snap_tol) and (b[1] - snap_tol) <= py0 <= (b[3] + snap_tol)
                for b in layer_fill_boxes
            )

        for ni, edges in adj.items():
            if len(edges) < 2:
                continue
            nx, ny = nodes[ni]
            # 同层/通孔焊盘中心与同网过孔中心仅豁免 90° L 形直角，绝不豁免 <80° 锐角酸蚀陷阱
            on_pad = _is_on_pad(nx, ny)
            on_via = _is_on_via(nx, ny)
            forbid_acute = bool(cfg.get("forbid_acute_angles", True))
            forbid_right = bool(cfg.get("forbid_right_angle_corners", True))
            is_corner = len(edges) == 2
            for i in range(len(edges)):
                o1, tid1, vx1, vy1 = edges[i]
                n1 = math.hypot(vx1, vy1)
                if n1 < min_len:
                    continue
                for j in range(i + 1, len(edges)):
                    o2, tid2, vx2, vy2 = edges[j]
                    n2 = math.hypot(vx2, vy2)
                    if n2 < min_len:
                        continue
                    cos_t = max(-1.0, min(1.0, (vx1 * vx2 + vy1 * vy2) / (n1 * n2)))
                    angle = math.degrees(math.acos(cos_t))
                    code, sev = None, "BLOCK"
                    if forbid_acute and angle < acute_max:
                        code, sev = "PCB.ROUTE.ACUTE_ANGLE", "BLOCK"
                    elif forbid_right and (net not in exempt_set) and is_corner and (not on_pad) and (not on_via) and ang_min <= angle <= ang_max:
                        code, sev = "PCB.ROUTE.RIGHT_ANGLE", right_sev
                    if code:
                        rec = {
                            "code": code,
                            "net": net,
                            "layer": layer,
                            "x": round(nx, 3),
                            "y": round(ny, 3),
                            "angle_deg": round(angle, 2),
                            "track_ids": [tid1, tid2],
                        }
                        if (not on_pad) and stub_max is not None:
                            if n1 <= stub_max and _is_on_pad(*nodes[o1]):
                                rec["hint"] = "pad_micro_stub"
                                rec["stub_track_id"] = tid1
                                rec["pad_target"] = [round(nodes[o1][0], 3), round(nodes[o1][1], 3)]
                            elif n2 <= stub_max and _is_on_pad(*nodes[o2]):
                                rec["hint"] = "pad_micro_stub"
                                rec["stub_track_id"] = tid2
                                rec["pad_target"] = [round(nodes[o2][0], 3), round(nodes[o2][1], 3)]
                        _emit(sev, rec)

        # 悬空死端残线校验（Dangling Stub）：仅在完整板级拓扑且该层无同网铺铜时启用，防天线效应与开路反射
        if check_dangling and complete_topo and (net, layer) not in pour_set:
            for ni, edges in adj.items():
                if len(edges) != 1:
                    continue
                nx, ny = nodes[ni]
                if _is_on_pad(nx, ny) or _is_inside_pad_copper(nx, ny) or _is_on_via(nx, ny) or _is_on_arc_ep(nx, ny) or _is_inside_fill(nx, ny):
                    continue
                _o, tid_s, vx_s, vy_s = edges[0]
                _emit(dangling_sev, {
                    "code": "PCB.ROUTE.DANGLING_STUB",
                    "net": net,
                    "layer": layer,
                    "track_id": tid_s,
                    "track_ids": [tid_s],
                    "x": round(nx, 3),
                    "y": round(ny, 3),
                    "length_mm": round(math.hypot(vx_s, vy_s) * coord_to_mm, 3),
                })

        # 线段方向与 45° 跨区斜线校验：主干横平竖直(0°/90°) + 45° 短切角，禁止任意角度斜线，告警超长 45° 跨区斜线
        diag45_segs = []  # (tid, p1, p2, seg_len_mm, slope_sign)
        for tid, p1, p2 in segs:
            dx, dy = p2[0] - p1[0], p2[1] - p1[1]
            seg_len = math.hypot(dx, dy)
            if seg_len < min_len:
                continue
            ang = math.degrees(math.atan2(abs(dy), abs(dx)))
            is_ortho = (ang <= orient_tol) or ((90 - ang) <= orient_tol)
            is_diag45 = abs(ang - 45) <= orient_tol
            seg_len_mm = seg_len * coord_to_mm
            if is_ortho:
                continue
            if is_diag45:
                slope_sign = 1 if (dx * dy) >= 0.0 else -1
                diag45_segs.append((tid, p1, p2, seg_len_mm, slope_sign))
            elif forbid_non_45 and (net not in exempt_set) and seg_len >= orient_min_len:
                dev = min(ang, abs(ang - 45), 90 - ang)
                _emit(non_45_sev, {
                    "code": "PCB.ROUTE.NON_45_ANGLE",
                    "net": net,
                    "layer": layer,
                    "track_id": tid,
                    "track_ids": [tid],
                    "x": round(p1[0], 3),
                    "y": round(p1[1], 3),
                    "x1": round(p1[0], 3),
                    "y1": round(p1[1], 3),
                    "x2": round(p2[0], 3),
                    "y2": round(p2[1], 3),
                    "angle_deg": round(ang, 2),
                    "deviation_deg": round(dev, 2),
                    "length_mm": round(seg_len_mm, 3),
                })

        if forbid_long_45 and diag45_segs:
            n_d = len(diag45_segs)
            visited = [False] * n_d
            for i in range(n_d):
                if visited[i]:
                    continue
                comp = []
                stack = [i]
                visited[i] = True
                while stack:
                    cur = stack.pop()
                    comp.append(cur)
                    _tid_c, c1, c2, _len_c, sl_c = diag45_segs[cur]
                    for j in range(n_d):
                        if visited[j] or diag45_segs[j][4] != sl_c:
                            continue
                        _tid_j, j1, j2, _len_j, _sl_j = diag45_segs[j]
                        if (
                            math.hypot(c1[0] - j1[0], c1[1] - j1[1]) <= snap_tol
                            or math.hypot(c1[0] - j2[0], c1[1] - j2[1]) <= snap_tol
                            or math.hypot(c2[0] - j1[0], c2[1] - j1[1]) <= snap_tol
                            or math.hypot(c2[0] - j2[0], c2[1] - j2[1]) <= snap_tol
                        ):
                            visited[j] = True
                            stack.append(j)
                comp.sort()
                total_len_mm = sum(diag45_segs[k][3] for k in comp)
                if total_len_mm > max_45_mm:
                    first = diag45_segs[comp[0]]
                    last = diag45_segs[comp[-1]]
                    _emit(long_45_sev, {
                        "code": "PCB.ROUTE.LONG_DIAGONAL",
                        "net": net,
                        "layer": layer,
                        "x": round(first[1][0], 3),
                        "y": round(first[1][1], 3),
                        "x1": round(first[1][0], 3),
                        "y1": round(first[1][1], 3),
                        "x2": round(last[2][0], 3),
                        "y2": round(last[2][1], 3),
                        "length_mm": round(total_len_mm, 3),
                        "max_45_chamfer_len_mm": max_45_mm,
                        "track_ids": [diag45_segs[k][0] for k in comp],
                    })

        # 双层板底层 GND 参考平面割裂预警（四层及以上板不误报）
        if check_ref_cut and has_bottom_gnd_pour and (not has_inner_layer) and layer == 2 and (not _is_gnd_net(net)):
            vis_n = set()
            for start_ni in sorted(adj):
                if start_ni in vis_n:
                    continue
                comp_nodes = set()
                stack = [start_ni]
                vis_n.add(start_ni)
                while stack:
                    cn = stack.pop()
                    comp_nodes.add(cn)
                    for nb, _t, _vx, _vy in adj[cn]:
                        if nb not in vis_n:
                            vis_n.add(nb)
                            stack.append(nb)
                # 统计该连通分支内每条无向边一次（以 (min(u,v), max(u,v), tid) 去重）
                seen_e = set()
                comp_len = 0.0
                comp_tids = []
                for cn in sorted(comp_nodes):
                    for nb, tid_e, vx_e, vy_e in adj[cn]:
                        key = (min(cn, nb), max(cn, nb), tid_e)
                        if key in seen_e:
                            continue
                        seen_e.add(key)
                        comp_len += math.hypot(vx_e, vy_e) * coord_to_mm
                        if tid_e not in comp_tids:
                            comp_tids.append(tid_e)
                if comp_len > bottom_ref_max_mm:
                    sx, sy = nodes[start_ni]
                    _emit(ref_cut_sev, {
                        "code": "PCB.ROUTE.REF_PLANE_CUT",
                        "net": net,
                        "layer": layer,
                        "x": round(sx, 3),
                        "y": round(sy, 3),
                        "length_mm": round(comp_len, 3),
                        "bottom_ref_layer_max_trace_mm": bottom_ref_max_mm,
                        "track_ids": comp_tids,
                    })

    # 信号换层过孔回流地孔距离校验（EMC 回流闭环）
    if check_via_ret and gnd_return_pts:
        for vx, vy, vnet in via_pts:
            if not vnet or _is_power_net(vnet):
                continue
            min_d_mm = min(math.hypot(vx - gx, vy - gy) for gx, gy in gnd_return_pts) * coord_to_mm
            if min_d_mm > max_via_gnd_mm:
                _emit(via_ret_sev, {
                    "code": "PCB.ROUTE.VIA_NO_RETURN_GND",
                    "net": vnet,
                    "x": round(vx, 3),
                    "y": round(vy, 3),
                    "nearest_gnd_mm": round(min_d_mm, 3),
                    "max_signal_via_to_gnd_mm": max_via_gnd_mm,
                })

    # 单信号网过度换层过孔校验（寄生电感与通道效率；排除电源/地网）
    if check_exc_vias and via_pts:
        sig_via_counts = defaultdict(int)
        for _vx, _vy, vnet in via_pts:
            if vnet and not _is_power_net(vnet):
                sig_via_counts[vnet] += 1
        for vnet, vcnt in sorted(sig_via_counts.items()):
            if vcnt > max_sig_vias:
                _emit(exc_vias_sev, {
                    "code": "PCB.ROUTE.EXCESSIVE_VIAS",
                    "net": vnet,
                    "via_count": vcnt,
                    "max_signal_net_vias": max_sig_vias,
                })

    # 同心/重叠过孔校验（防重复堆叠与异规格同心钻孔破损）
    if check_concentric and len(via_meta) >= 2:
        for i in range(len(via_meta)):
            x1, y1, n1, d1 = via_meta[i]
            for j in range(i + 1, len(via_meta)):
                x2, y2, n2, d2 = via_meta[j]
                d_mm = math.hypot(x2 - x1, y2 - y1) * coord_to_mm
                if d_mm <= concentric_tol_mm:
                    _emit(concentric_sev, {
                        "code": "PCB.ROUTE.CONCENTRIC_VIA",
                        "net": n1 or n2,
                        "nets": [n1, n2],
                        "x": round(x1, 3),
                        "y": round(y1, 3),
                        "dist_mm": round(d_mm, 4),
                        "hole_dia_pair_mm": [round(d1, 3) if d1 is not None else None, round(d2, 3) if d2 is not None else None],
                    })

    # 普通过孔落入非散热贴片焊盘开窗预警（Via-in-Pad 吸锡虚焊风险；盖油≠树脂塞孔盖帽）
    # 紧凑 QFN/DFN EPAD 内过孔单独记录制造工艺提示（不按普通贴片盘中孔误报 WARN）
    epad_via_notes = []
    if check_via_smd and via_meta:
        for vx, vy, vnet, _vd in via_meta:
            hit_smd = False
            for px, py, hw_mm, hh_mm, pl, pnet, pw_mm, ph_mm in smd_pad_boxes:
                if abs(vx - px) * coord_to_mm <= hw_mm and abs(vy - py) * coord_to_mm <= hh_mm:
                    _emit(via_smd_sev, {
                        "code": "PCB.ROUTE.VIA_IN_SMD_PAD",
                        "net": vnet or pnet,
                        "layer": pl,
                        "x": round(vx, 3),
                        "y": round(vy, 3),
                        "pad_size_mm": [round(pw_mm, 3), round(ph_mm, 3)],
                    })
                    hit_smd = True
                    break
            if not hit_smd and compact_epad_boxes:
                for px, py, hw_mm, hh_mm, pl, pnet, pw_mm, ph_mm in compact_epad_boxes:
                    if abs(vx - px) * coord_to_mm <= hw_mm and abs(vy - py) * coord_to_mm <= hh_mm:
                        epad_via_notes.append({
                            "net": vnet or pnet,
                            "layer": pl,
                            "x": round(vx, 3),
                            "y": round(vy, 3),
                            "pad_size_mm": [round(pw_mm, 3), round(ph_mm, 3)],
                        })
                        break

    # 细走线接入焊盘（SMD 贴片焊盘 / TH 通孔焊盘）的泪滴收尾审计（过孔默认不加泪滴；已被同网同层 Fill 泪滴覆盖则自动豁免）
    fill_pts = defaultdict(list)
    for fc in data.get("fill_centers", []) or []:
        if isinstance(fc, dict) and _is_num(fc.get("x")) and _is_num(fc.get("y")) and isinstance(fc.get("layer"), int):
            fill_pts[(str(fc.get("net") or "").strip(), int(fc["layer"]))].append((float(fc["x"]), float(fc["y"])))

    teardrop_candidates = []
    if check_teardrop and not bool(data.get("has_teardrops", False)) and (th_pad_targets or smd_pad_targets):
        seen_td = set()
        for t in tracks:
            if not isinstance(t, dict):
                continue
            w_mm = _track_width_mm(t)
            if w_mm is None or w_mm > teardrop_max_w_mm:
                continue
            vals = (t.get("x1"), t.get("y1"), t.get("x2"), t.get("y2"))
            if not all(_is_num(v) for v in vals):
                continue
            x1, y1, x2, y2 = (float(v) for v in vals)
            ang = math.degrees(math.atan2(abs(y2 - y1), abs(x2 - x1)))
            is_horiz = ang <= orient_tol
            is_vert = abs(ang - 90) <= orient_tol
            tnet = str(t.get("net") or "").strip()
            tlayer = t.get("layer")
            for ex, ey in ((x1, y1), (x2, y2)):
                matched = False
                for tx, ty, tg_net, outer_mm in th_pad_targets:
                    if outer_mm < w_mm * teardrop_min_ratio:
                        continue
                    if tnet and tg_net and tnet != tg_net:
                        continue
                    if math.hypot(ex - tx, ey - ty) <= snap_tol:
                        cov_net = tnet or tg_net
                        if not any(math.hypot(fx - tx, fy - ty) <= (snap_tol + snap_tol) for fx, fy in fill_pts.get((cov_net, tlayer), [])):
                            key = (cov_net, tlayer, round(tx, 2), round(ty, 2))
                            if key not in seen_td:
                                seen_td.add(key)
                                teardrop_candidates.append((cov_net, round(w_mm, 3)))
                        matched = True
                        break
                if matched:
                    continue
                for px, py, pl, pnet, pw_mm, ph_mm in smd_pad_targets:
                    if pl != tlayer:
                        continue
                    if tnet and pnet and tnet != pnet:
                        continue
                    if math.hypot(ex - px, ey - py) > snap_tol:
                        continue
                    across_mm = ph_mm if is_horiz else (pw_mm if is_vert else min(pw_mm, ph_mm))
                    if across_mm < w_mm * teardrop_min_ratio:
                        continue
                    cov_net = tnet or pnet
                    if not any(math.hypot(fx - px, fy - py) <= (snap_tol + snap_tol) for fx, fy in fill_pts.get((cov_net, tlayer), [])):
                        key = (cov_net, tlayer, round(px, 2), round(py, 2))
                        if key not in seen_td:
                            seen_td.add(key)
                            teardrop_candidates.append((cov_net, round(w_mm, 3)))
                    break
        if teardrop_candidates:
            sample_nets = sorted(set(c[0] for c in teardrop_candidates if c[0]))[:8]
            min_w = min(c[1] for c in teardrop_candidates)
            _emit(teardrop_sev, {
                "code": "PCB.ROUTE.TEARDROP_RECOMMENDED",
                "net": ",".join(sample_nets),
                "candidate_count": len(teardrop_candidates),
                "min_trace_width_mm": min_w,
                "max_fine_trace_mm": teardrop_max_w_mm,
                "sample_nets": sample_nets,
            })

    # 贴片焊盘出线规范检查：禁止从焊盘四角斜出或偏离焊盘边中点出线（须沿焊盘轴向居中正交直出再转 45°）
    if check_pad_exit and smd_pad_boxes:
        seen_pad_exit = set()
        for t in tracks:
            if not isinstance(t, dict):
                continue
            vals = (t.get("x1"), t.get("y1"), t.get("x2"), t.get("y2"))
            if not all(_is_num(v) for v in vals) or not isinstance(t.get("layer"), int):
                continue
            x1, y1, x2, y2 = (float(v) for v in vals)
            seg_l = math.hypot(x2 - x1, y2 - y1)
            if seg_l < pad_exit_min_len:
                continue
            tnet = str(t.get("net") or "").strip()
            tlayer = int(t["layer"])
            tid = str(t.get("id") or "")
            ang = math.degrees(math.atan2(abs(y2 - y1), abs(x2 - x1)))  # 0=水平, 90=垂直, 45=斜线
            is_horiz = ang <= orient_tol
            is_vert = abs(ang - 90) <= orient_tol
            is_diag = (not is_horiz) and (not is_vert)
            for ex, ey, ox, oy in ((x1, y1, x2, y2), (x2, y2, x1, y1)):
                for px, py, hw_mm, hh_mm, pl, pnet, pw_mm, ph_mm in smd_pad_boxes:
                    if pl != tlayer:
                        continue
                    if tnet and pnet and tnet != pnet:
                        continue
                    dx_mm = abs(ex - px) * coord_to_mm
                    dy_mm = abs(ey - py) * coord_to_mm
                    if dx_mm > hw_mm + snap_tol * coord_to_mm or dy_mm > hh_mm + snap_tol * coord_to_mm:
                        continue
                    # 仅检查真正伸出焊盘外的出线段（排除完全落在焊盘内部的微连线）
                    if abs(ox - px) * coord_to_mm <= hw_mm and abs(oy - py) * coord_to_mm <= hh_mm:
                        continue
                    pkey = (tnet or pnet, tlayer, round(px, 1), round(py, 1), tid)
                    if pkey in seen_pad_exit:
                        continue
                    if is_diag:
                        seen_pad_exit.add(pkey)
                        _emit(pad_exit_sev, {
                            "code": "PCB.ROUTE.PAD_CORNER_EXIT",
                            "kind": "diagonal_from_pad",
                            "net": tnet or pnet,
                            "layer": tlayer,
                            "track_id": tid,
                            "x": round(px, 2),
                            "y": round(py, 2),
                            "angle_deg": round(ang, 1),
                            "pad_size_mm": [round(pw_mm, 3), round(ph_mm, 3)],
                            "suggested_axial_exit_mm": round(max(hw_mm, hh_mm) + pad_exit_margin_mm, 2),
                        })
                        break
                    if is_horiz and dy_mm > hh_mm * pad_exit_off_ratio:
                        seen_pad_exit.add(pkey)
                        _emit(pad_exit_sev, {
                            "code": "PCB.ROUTE.PAD_CORNER_EXIT",
                            "kind": "off_center_horiz",
                            "net": tnet or pnet,
                            "layer": tlayer,
                            "track_id": tid,
                            "x": round(px, 2),
                            "y": round(py, 2),
                            "offset_mm": round(dy_mm, 3),
                            "pad_size_mm": [round(pw_mm, 3), round(ph_mm, 3)],
                            "suggested_axial_exit_mm": round(hw_mm + pad_exit_margin_mm, 2),
                        })
                        break
                    if is_vert and dx_mm > hw_mm * pad_exit_off_ratio:
                        seen_pad_exit.add(pkey)
                        _emit(pad_exit_sev, {
                            "code": "PCB.ROUTE.PAD_CORNER_EXIT",
                            "kind": "off_center_vert",
                            "net": tnet or pnet,
                            "layer": tlayer,
                            "track_id": tid,
                            "x": round(px, 2),
                            "y": round(py, 2),
                            "offset_mm": round(dx_mm, 3),
                            "pad_size_mm": [round(pw_mm, 3), round(ph_mm, 3)],
                            "suggested_axial_exit_mm": round(hh_mm + pad_exit_margin_mm, 2),
                        })
                        break

    # 擦边焊盘检测（Grazing Pad Entry）：走线中心线落在同网 SMD 焊盘边缘外、仅靠半线宽擦边搭接（无任何主线进盘）
    if check_pad_grazing and pad_copper_boxes:
        def _seg_local_rect_dist(ax, ay, bx, by, hw, hh):
            """局部坐标系中线段到轴对齐矩形 [-hw,hw]x[-hh,hh] 的最短距离（0 表示中心线已进入/相交焊盘内）。"""
            def _pt_d(qx, qy):
                return math.hypot(max(abs(qx) - hw, 0), max(abs(qy) - hh, 0))
            best = min(_pt_d(ax, ay), _pt_d(bx, by))
            if best == 0:
                return 0
            dx, dy = bx - ax, by - ay
            l2 = dx * dx + dy * dy
            ts = []
            if dx != 0:
                for ex in (-hw, hw):
                    t = (ex - ax) / dx
                    if 0 < t < 1:
                        ts.append(t)
            if dy != 0:
                for ey in (-hh, hh):
                    t = (ey - ay) / dy
                    if 0 < t < 1:
                        ts.append(t)
            if l2 > 0:
                for cx in (-hw, hw):
                    for cy in (-hh, hh):
                        t = ((cx - ax) * dx + (cy - ay) * dy) / l2
                        if 0 < t < 1:
                            ts.append(t)
            for t in ts:
                d = _pt_d(ax + t * dx, ay + t * dy)
                if d < best:
                    best = d
                    if best == 0:
                        return 0
            return best

        tracks_by_nl = defaultdict(list)
        for t in tracks:
            if not isinstance(t, dict) or not isinstance(t.get("layer"), int):
                continue
            vals = (t.get("x1"), t.get("y1"), t.get("x2"), t.get("y2"))
            if not all(_is_num(v) for v in vals):
                continue
            tw = None
            if _is_num(t.get("w")) and float(t["w"]) > 0:
                tw = float(t["w"])
            elif _is_num(t.get("width_mm")) and float(t["width_mm"]) > 0:
                tw = float(t["width_mm"]) / coord_to_mm
            elif _is_num(t.get("width_mil")) and float(t["width_mil"]) > 0:
                tw = float(t["width_mil"]) / coord_to_mil
            if tw is None:
                continue
            tnet = str(t.get("net") or "").strip()
            if not tnet:
                continue
            tracks_by_nl[(tnet, int(t["layer"]))].append((
                str(t.get("id") or ""), float(vals[0]), float(vals[1]), float(vals[2]), float(vals[3]), tw / 2,
            ))

        seen_grazing = set()
        for px, py, hw_c, hh_c, cr, sr, pl, pnet in pad_copper_boxes:
            if pl not in (1, 2) or not pnet or (pnet, pl) in pour_set:
                continue
            cand_tracks = tracks_by_nl.get((pnet, pl))
            if not cand_tracks:
                continue
            pad_r = math.hypot(hw_c, hh_c)
            has_center_entry = False
            best_graze = None  # (d_edge, tid, half_w)
            for tid, x1, y1, x2, y2, half_w in cand_tracks:
                # 快速外接框预过滤
                lim = pad_r + half_w + snap_tol
                if max(x1, x2) < px - lim or min(x1, x2) > px + lim or max(y1, y2) < py - lim or min(y1, y2) > py + lim:
                    continue
                ax = (x1 - px) * cr + (y1 - py) * sr
                ay = -(x1 - px) * sr + (y1 - py) * cr
                bx = (x2 - px) * cr + (y2 - py) * sr
                by = -(x2 - px) * sr + (y2 - py) * cr
                d_edge = _seg_local_rect_dist(ax, ay, bx, by, hw_c, hh_c)
                if d_edge <= max(0, -pad_grazing_min_depth):
                    has_center_entry = True
                    break
                if d_edge <= half_w + snap_tol:
                    if best_graze is None or d_edge < best_graze[0]:
                        best_graze = (d_edge, tid, half_w)
            if (not has_center_entry) and best_graze is not None:
                d_edge, tid, half_w = best_graze
                gkey = (pnet, pl, round(px, 1), round(py, 1))
                if gkey not in seen_grazing:
                    seen_grazing.add(gkey)
                    _emit(pad_grazing_sev, {
                        "code": "PCB.ROUTE.PAD_GRAZING",
                        "net": pnet,
                        "layer": pl,
                        "track_id": tid,
                        "track_ids": [tid],
                        "x": round(px, 2),
                        "y": round(py, 2),
                        "centerline_outside_mil": round(d_edge * coord_to_mil, 2),
                        "centerline_outside_mm": round(d_edge * coord_to_mm, 3),
                        "trace_width_mil": round(half_w * 2 * coord_to_mil, 2),
                    })

    # 试排时旧孔只提供回流参考，新孔参与禁区判定。检查整板时覆盖全部孔。
    checked_vias = (data.get("via_centers") or []) if candidate_vias is None else candidate_vias
    extra, escape_scope = escape.check(data, escape_tracks, checked_vias)
    for rec in extra:
        _emit(rec["severity"], rec)
    all_findings = violations + warnings
    acute_cnt = sum(1 for v in violations if v["code"] == "PCB.ROUTE.ACUTE_ANGLE")
    right_cnt = sum(1 for v in all_findings if v["code"] == "PCB.ROUTE.RIGHT_ANGLE")
    non45_cnt = sum(1 for v in all_findings if v["code"] == "PCB.ROUTE.NON_45_ANGLE")
    long45_cnt = sum(1 for v in all_findings if v["code"] == "PCB.ROUTE.LONG_DIAGONAL")
    dangling_cnt = sum(1 for v in all_findings if v["code"] == "PCB.ROUTE.DANGLING_STUB")
    via_ret_cnt = sum(1 for v in all_findings if v["code"] == "PCB.ROUTE.VIA_NO_RETURN_GND")
    ref_cut_cnt = sum(1 for v in all_findings if v["code"] == "PCB.ROUTE.REF_PLANE_CUT")
    exc_via_cnt = sum(1 for v in all_findings if v["code"] == "PCB.ROUTE.EXCESSIVE_VIAS")
    conc_via_cnt = sum(1 for v in all_findings if v["code"] == "PCB.ROUTE.CONCENTRIC_VIA")
    via_smd_cnt = sum(1 for v in all_findings if v["code"] == "PCB.ROUTE.VIA_IN_SMD_PAD")
    pad_exit_cnt = sum(1 for v in all_findings if v["code"] == "PCB.ROUTE.PAD_CORNER_EXIT")
    pad_grazing_cnt = sum(1 for v in all_findings if v["code"] == "PCB.ROUTE.PAD_GRAZING")
    stub_cnt = sum(1 for v in all_findings if v.get("hint") == "pad_micro_stub")
    overall = "BLOCK" if violations else ("PASS_WITH_WARN" if warnings else "PASS")
    return {
        "overall": overall,
        "segment_count": seg_total,
        "acute_angle_count": acute_cnt,
        "right_angle_count": right_cnt,
        "non_45_angle_count": non45_cnt,
        "long_45_diagonal_count": long45_cnt,
        "dangling_stub_count": dangling_cnt,
        "via_no_return_gnd_count": via_ret_cnt,
        "ref_plane_cut_count": ref_cut_cnt,
        "excessive_via_net_count": exc_via_cnt,
        "concentric_via_count": conc_via_cnt,
        "via_in_smd_pad_count": via_smd_cnt,
        "pad_corner_exit_count": pad_exit_cnt,
        "escape_scope": escape_scope,
        "pad_grazing_count": pad_grazing_cnt,
        "teardrop_candidate_count": len(teardrop_candidates),
        "pad_micro_stub_count": stub_cnt,
        "acute_angle_max_deg": acute_max,
        "angle_window_deg": [ang_min, ang_max],
        "orientation_tol_deg": orient_tol,
        "max_45_chamfer_len_mm": max_45_mm,
        "max_signal_via_to_gnd_mm": max_via_gnd_mm,
        "bottom_ref_layer_max_trace_mm": bottom_ref_max_mm,
        "max_signal_net_vias": max_sig_vias,
        "concentric_via_tol_mm": concentric_tol_mm,
        "thermal_epad_min_dim_mm": epad_min_mm,
        "thermal_epad_topo_min_dim_mm": epad_topo_min_mm,
        "epad_via_info_count": len(epad_via_notes),
        "epad_via_notes": epad_via_notes,
        "violations": violations,
        "warnings": warnings,
    }


def _routing_item_matches_nets(item, only_nets):
    """判断单条布线违例/预警是否属于本次关注的改动网络集合。"""
    if not isinstance(item, dict):
        return False
    nets = item.get("nets")
    if isinstance(nets, list) and any(str(n or "").strip() in only_nets for n in nets):
        return True
    s_nets = item.get("sample_nets")
    if isinstance(s_nets, list) and any(str(n or "").strip() in only_nets for n in s_nets):
        return True
    net_val = str(item.get("net") or "").strip()
    if not net_val:
        return False
    if net_val in only_nets:
        return True
    return any(part.strip() in only_nets for part in net_val.split(",") if part.strip())


def filter_routing_report_by_nets(rep, only_nets):
    """增量过滤：只保留涉及 only_nets 的违例与预警，避免每次小改线都重审全板未动网络。"""
    norm_nets = {str(n).strip() for n in (only_nets or []) if str(n).strip()}
    if not norm_nets:
        return rep
    v_keep = [v for v in (rep.get("violations") or []) if _routing_item_matches_nets(v, norm_nets)]
    w_keep = [w for w in (rep.get("warnings") or []) if _routing_item_matches_nets(w, norm_nets)]
    out = dict(rep)
    out["violations"] = v_keep
    out["warnings"] = w_keep
    out["only_nets"] = sorted(norm_nets)
    all_f = v_keep + w_keep
    out["acute_angle_count"] = sum(1 for v in v_keep if v.get("code") == "PCB.ROUTE.ACUTE_ANGLE")
    out["right_angle_count"] = sum(1 for x in all_f if x.get("code") == "PCB.ROUTE.RIGHT_ANGLE")
    out["non_45_angle_count"] = sum(1 for x in all_f if x.get("code") == "PCB.ROUTE.NON_45_ANGLE")
    out["long_45_diagonal_count"] = sum(1 for x in all_f if x.get("code") == "PCB.ROUTE.LONG_DIAGONAL")
    out["dangling_stub_count"] = sum(1 for x in all_f if x.get("code") == "PCB.ROUTE.DANGLING_STUB")
    out["via_no_return_gnd_count"] = sum(1 for x in all_f if x.get("code") == "PCB.ROUTE.VIA_NO_RETURN_GND")
    out["ref_plane_cut_count"] = sum(1 for x in all_f if x.get("code") == "PCB.ROUTE.REF_PLANE_CUT")
    out["excessive_via_net_count"] = sum(1 for x in all_f if x.get("code") == "PCB.ROUTE.EXCESSIVE_VIAS")
    out["concentric_via_count"] = sum(1 for x in all_f if x.get("code") == "PCB.ROUTE.CONCENTRIC_VIA")
    out["via_in_smd_pad_count"] = sum(1 for x in all_f if x.get("code") == "PCB.ROUTE.VIA_IN_SMD_PAD")
    out["pad_corner_exit_count"] = sum(1 for x in all_f if x.get("code") == "PCB.ROUTE.PAD_CORNER_EXIT")
    out["pad_grazing_count"] = sum(1 for x in all_f if x.get("code") == "PCB.ROUTE.PAD_GRAZING")
    out["pad_micro_stub_count"] = sum(1 for x in all_f if x.get("hint") == "pad_micro_stub")
    out["overall"] = "BLOCK" if v_keep else ("PASS_WITH_WARN" if w_keep else "PASS")
    return out


def _routing_issue_sig(it):
    has_xy = _is_num(it.get("x")) and _is_num(it.get("y"))
    return (
        str(it.get("code") or ""),
        str(it.get("net") or ""),
        it.get("layer"),
        round(float(it["x"]), 1) if has_xy else None,
        round(float(it["y"]), 1) if has_xy else None,
        "" if has_xy else str(it.get("track_id") or ""),
        str(it.get("ref") or ""), tuple(it.get("end") or []), tuple(it.get("expected") or []),
    )


def diff_routing_reports(base_rep, cur_rep):
    """增量差分：将当前检查结果与历史基线对比，分离新增项与已确认历史未变项。"""
    if not isinstance(base_rep, dict):
        raise ValueError("baseline 布线报告必须为 JSON 对象")
    b_vs = {_routing_issue_sig(x) for x in (base_rep.get("violations") or []) if isinstance(x, dict)}
    b_ws = {_routing_issue_sig(x) for x in (base_rep.get("warnings") or []) if isinstance(x, dict)}
    c_vs_list = [x for x in (cur_rep.get("violations") or []) if isinstance(x, dict)]
    c_ws_list = [x for x in (cur_rep.get("warnings") or []) if isinstance(x, dict)]
    c_vs = {_routing_issue_sig(x) for x in c_vs_list}
    c_ws = {_routing_issue_sig(x) for x in c_ws_list}
    new_vs = [x for x in c_vs_list if _routing_issue_sig(x) not in b_vs]
    new_ws = [x for x in c_ws_list if _routing_issue_sig(x) not in b_ws]
    return {
        "new_violations": new_vs,
        "new_warnings": new_ws,
        "unchanged_violation_count": len(c_vs_list) - len(new_vs),
        "unchanged_warning_count": len(c_ws_list) - len(new_ws),
        "resolved_violation_count": len(b_vs - c_vs),
        "resolved_warning_count": len(b_ws - c_ws),
    }


_DIFF_PAIR_PATTERNS = (
    (re.compile(r"^(.+?)(?:_?P|\+)$", re.IGNORECASE), ("_N", "N", "-")),
    (re.compile(r"^(.+?)_DP$", re.IGNORECASE), ("_DM",)),
    (re.compile(r"^(.+?)DP$", re.IGNORECASE), ("DM",)),
    (re.compile(r"^(.+?)D\+$", re.IGNORECASE), ("D-",)),
    (re.compile(r"^(.+?)485_?A$", re.IGNORECASE), ("485B", "485_B")),
    (re.compile(r"^(.+?)CAN_?H$", re.IGNORECASE), ("CANL", "CAN_L")),
)


_NON_DIFF_STEM_RE = re.compile(
    r"^(?:(?:.*[_-])?(?:LCD|BL|RGB|IR)?LED|KEY|BTN|BUTTON|SW|BAT|VBAT|PWR|POWER|VCC|VDD|VIN|VOUT|GND|MOT|MOTOR|RELAY|BUZZ|BEEP|NTC|SPK|FAN|SOL|LAMP|HALL|IR)\d*$",
    re.IGNORECASE,
)


def timing_window(paths, reference, windows_ps=None):
    """Compare explicitly traced source-to-sink paths. No default tolerance or velocity."""
    if not isinstance(paths, dict) or reference not in paths or len(paths) < 2:
        raise ValueError("需提供参考路径和至少一条被比较的路径")
    windows_ps = {} if windows_ps is None else windows_ps
    if not isinstance(windows_ps, dict) or set(windows_ps) - (set(paths) - {reference}):
        raise ValueError("时延窗口必须对应被比较路径")
    def number(x):
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
            raise ValueError("时序参数必须为有限数值")
        return x
    delay = {}
    for name, item in paths.items():
        if not isinstance(item, dict) or not item.get("segments"):
            raise ValueError(f"{name} 缺少路径")
        # None indicates unknown package/via delay. Use an explicit zero for a PCB-only budget.
        d = item.get("other_ps")
        if d is not None:
            d = number(d)
        for part in item["segments"]:
            if not isinstance(part, dict):
                raise ValueError("路径段必须为对象")
            length = number(part.get("mm"))
            if length < 0:
                raise ValueError("路径长度不能为负")
            speed = part.get("ps_per_mm")
            if speed is None:
                d = None
            elif number(speed) <= 0:
                raise ValueError("单位长度传播时延必须为正")
            elif d is not None:
                d += length * speed
        delay[name] = d
    out = {}
    for name, value in delay.items():
        if name == reference:
            continue
        skew = None if value is None or delay[reference] is None else value - delay[reference]
        status = "UNKNOWN"
        if name in windows_ps:
            win = windows_ps[name]
            if not isinstance(win, (list, tuple)) or len(win) != 2 or number(win[0]) > number(win[1]):
                raise ValueError("窗口需按有符号下限、上限排列")
            if skew is not None:
                status = "IN_WINDOW" if win[0] <= skew <= win[1] else "OUT_OF_WINDOW"
        out[name] = {"skew_ps": skew, "status": status}
    return {"reference": reference, "delay_ps": delay, "comparisons": out}


def _numbered_pair(name):
    """Candidate naming only. Preserve channel IDs and suffixes."""
    for rx, repl in (
        (r"^(.*?)(DP)([_-]?\d+|[_-]P\d+)_?$", "DM"),
        (r"^(.*?(?:RS[-_]?485|485)[_-]?)(A)(\d*)$", "B"),
        (r"^(.*?CAN[_-]?)(H)(\d*)$", "L"),
        (r"^(.*?(?:TX|RX|CLK|CK|DQS)\d*_?)(P)(_+)$", "N"),
    ):
        hit = re.fullmatch(rx, name, re.IGNORECASE)
        if hit:
            return name[:hit.start(2)] + repl + name[hit.end(2):]
    return None





def _auto_detect_diff_pairs(net_names):
    """按常见工程命名自动配对差分网（*_P/*_N, *+/*-, DP/DM, 485A/485B, CANH/CANL）。"""
    net_set = {str(n).strip() for n in net_names if str(n).strip()}
    upper_map = {n.upper(): n for n in net_set}
    alias = defaultdict(list)
    for name in net_set:
        for part in name.upper().split("/"):
            if re.fullmatch(r"(?:.*_)?(?:MIPI|DSI|CSI|LVDS)[A-Z0-9_]*(?:CK|CLK|D[0-9]+|DATA[0-9]+)_?[PN]", part):
                alias[part].append(name)
    pairs = []
    used = set()
    for net in sorted(net_set):
        if net in used:
            continue
        nu = net.upper()
        if nu.endswith("+") and _NON_DIFF_STEM_RE.fullmatch(nu[:-1].strip("_-")):
            continue
        # 只给出候选，不以名称替代端点、工作模式或时序预算。
        cand = _numbered_pair(nu)
        if cand and cand in upper_map and upper_map[cand] not in used:
            mate = upper_map[cand]
            pairs.append({"name": f"{net}/{mate}", "net_p": net, "net_n": mate})
            used.update((net, mate))
            continue
        # 特殊前缀精确配对
        if nu in ("485A", "RS485A", "RS485_A"):
            cand_u = nu[:-1] + "B"
            if cand_u in upper_map and upper_map[cand_u] not in used:
                mate = upper_map[cand_u]
                pairs.append({"name": f"{net}/{mate}", "net_p": net, "net_n": mate})
                used.update((net, mate))
                continue
        if nu in ("CANH", "CAN_H"):
            cand_u = nu[:-1] + "L"
            if cand_u in upper_map and upper_map[cand_u] not in used:
                mate = upper_map[cand_u]
                pairs.append({"name": f"{net}/{mate}", "net_p": net, "net_n": mate})
                used.update((net, mate))
                continue
        if nu in ("D+", "USB_D+", "DP", "USB_DP"):
            cand_u = nu.replace("+", "-") if "+" in nu else nu[:-1] + "M"
            if cand_u in upper_map and upper_map[cand_u] not in used:
                mate = upper_map[cand_u]
                pairs.append({"name": f"{net}/{mate}", "net_p": net, "net_n": mate})
                used.update((net, mate))
                continue
        for rx, mates in _DIFF_PAIR_PATTERNS:
            m = rx.match(net)
            if not m:
                continue
            stem = m.group(1)
            if _NON_DIFF_STEM_RE.match(stem.strip("_-")):
                continue
            for suf in mates:
                cand_u = (stem + suf).upper()
                if cand_u in upper_map and upper_map[cand_u] != net and upper_map[cand_u] not in used:
                    mate = upper_map[cand_u]
                    pairs.append({"name": f"{net}/{mate}", "net_p": net, "net_n": mate})
                    used.update((net, mate))
                    break
            if net in used:
                break
    # 复用功能别名可带不同 GPIO 前缀，重复别名不得擅自配对。
    for name in sorted(alias):
        if not name.endswith("P"):
            continue
        pos, neg = alias[name], alias.get(name[:-1]+"N", [])
        if len(pos)==len(neg)==1 and pos[0]!=neg[0] and not used.intersection((pos[0],neg[0])):
            pairs.append({"name": pos[0]+"/"+neg[0], "net_p": pos[0], "net_n": neg[0]})
            used.update((pos[0],neg[0]))
    return pairs


def _pt_to_seg_dist_mm(px, py, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 <= 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _sample_coupling_gaps_mm(segs_a, segs_b, step_mm):
    """沿 segs_a 采样计算每个点到 segs_b 的最近中心距（mm），返回 (p90_mm, max_mm)。"""
    if not segs_a or not segs_b:
        return None, None
    dists = []
    for x1, y1, x2, y2 in segs_a:
        L = math.hypot(x2 - x1, y2 - y1)
        steps = max(1, int(L / max(step_mm, 1e-3)))
        for i in range(steps + 1):
            frac = i / steps
            px = x1 + frac * (x2 - x1)
            py = y1 + frac * (y2 - y1)
            dmin = min(_pt_to_seg_dist_mm(px, py, bx1, by1, bx2, by2) for bx1, by1, bx2, by2 in segs_b)
            dists.append(dmin)
    if not dists:
        return None, None
    dists.sort()
    p90_idx = min(len(dists) - 1, int((len(dists) - 1) * 9 / 10))
    return round(dists[p90_idx], 3), round(dists[-1], 3)


def check_diff_pairs(routing_data, cfg, rules_data=None, explicit_pairs=None):
    """差分对连接距离与对称性确定性审计：等长差、耦合间距、过孔对称性与线宽一致性。"""
    if not isinstance(routing_data, dict):
        raise ValueError("布线输入必须为 JSON 对象")
    unit = routing_data.get("unit", "pcb_mil")
    coord_scale = 1.0 if unit == "mm" else 0.0254
    def_skew = float(cfg["diff_pair_default_max_skew_mm"])
    def_gap = float(cfg["diff_pair_default_max_gap_mm"])
    def_via_diff = int(cfg["diff_pair_default_max_via_diff"])
    w_tol = float(cfg["diff_pair_width_tol_mm"])
    sample_step = float(cfg["diff_pair_sample_step_mm"])

    tracks = routing_data.get("tracks", []) or []
    polylines = routing_data.get("polylines", []) or []
    vias = routing_data.get("via_centers") if routing_data.get("via_centers") is not None else (routing_data.get("vias") or [])

    segs_by_net = defaultdict(list)
    widths_by_net = defaultdict(list)
    for t in tracks:
        if not isinstance(t, dict):
            continue
        net = str(t.get("net") or "").strip()
        vals = (t.get("x1"), t.get("y1"), t.get("x2"), t.get("y2"))
        if net and all(_is_num(v) for v in vals):
            segs_by_net[net].append(tuple(float(v) * coord_scale for v in vals))
            w = _track_width_mm(t)
            if w is not None:
                widths_by_net[net].append(w)
    for pl in polylines:
        if not isinstance(pl, dict):
            continue
        net = str(pl.get("net") or "").strip()
        if not net:
            continue
        w = _track_width_mm(pl)
        for a, b in _expand_polyline(pl):
            segs_by_net[net].append((a[0] * coord_scale, a[1] * coord_scale, b[0] * coord_scale, b[1] * coord_scale))
            if w is not None:
                widths_by_net[net].append(w)

    vias_by_net = defaultdict(int)
    for v in (vias or []):
        if isinstance(v, dict) and str(v.get("net") or "").strip():
            vias_by_net[str(v["net"]).strip()] += 1

    pair_specs = []
    if rules_data is not None:
        if not isinstance(rules_data, dict) or not isinstance(rules_data.get("pairs"), list):
            raise ValueError("差分对规则 JSON 缺少 pairs 数组")
        pair_specs = rules_data["pairs"]
    elif explicit_pairs:
        pair_specs = explicit_pairs
    else:
        pair_specs = _auto_detect_diff_pairs(segs_by_net.keys())

    results = []
    violations = []
    warnings = []
    for idx, ps in enumerate(pair_specs):
        if not isinstance(ps, dict):
            raise ValueError(f"pairs[{idx}] 必须为对象")
        np_name = str(ps.get("net_p") or "").strip()
        nn_name = str(ps.get("net_n") or "").strip()
        pname = str(ps.get("name") or f"{np_name}/{nn_name}")
        if not np_name or not nn_name:
            raise ValueError(f"差分对 {pname} 缺少 net_p 或 net_n")
        max_skew = float(ps["max_skew_mm"]) if _is_num(ps.get("max_skew_mm")) else def_skew
        max_gap = float(ps["max_gap_mm"]) if _is_num(ps.get("max_gap_mm")) else def_gap
        max_vdiff = int(ps["max_via_diff"]) if _is_num(ps.get("max_via_diff")) else def_via_diff
        strict_skew = bool(ps.get("strict_skew", rules_data is not None))

        sp = segs_by_net.get(np_name, [])
        sn = segs_by_net.get(nn_name, [])
        len_p = round(sum(math.hypot(x2 - x1, y2 - y1) for x1, y1, x2, y2 in sp), 3)
        len_n = round(sum(math.hypot(x2 - x1, y2 - y1) for x1, y1, x2, y2 in sn), 3)
        skew = round(abs(len_p - len_n), 3)
        vp = vias_by_net.get(np_name, 0)
        vn = vias_by_net.get(nn_name, 0)
        wp = round(min(widths_by_net[np_name]), 3) if widths_by_net.get(np_name) else None
        wn = round(min(widths_by_net[nn_name]), 3) if widths_by_net.get(nn_name) else None

        # 取双方向耦合距离较大值，防止漏检单边绕远
        p90_ab, max_ab = _sample_coupling_gaps_mm(sp, sn, sample_step)
        p90_ba, max_ba = _sample_coupling_gaps_mm(sn, sp, sample_step)
        gap_p90 = max(v for v in (p90_ab, p90_ba) if v is not None) if (p90_ab is not None or p90_ba is not None) else None
        gap_max = max(v for v in (max_ab, max_ba) if v is not None) if (max_ab is not None or max_ba is not None) else None

        row = {
            "name": pname,
            "net_p": np_name,
            "net_n": nn_name,
            "len_p_mm": len_p,
            "len_n_mm": len_n,
            "skew_mm": skew,
            "max_skew_mm": max_skew,
            "gap_p90_mm": gap_p90,
            "gap_max_mm": gap_max,
            "max_gap_mm": max_gap,
            "vias_p": vp,
            "vias_n": vn,
            "max_via_diff": max_vdiff,
            "width_p_mm": wp,
            "width_n_mm": wn,
        }
        results.append(row)

        if not sp or not sn:
            violations.append({
                "severity": "BLOCK",
                "code": "PCB.DIFF.MISSING_NET",
                "detail": f"差分对 {pname} 存在未布线网络：{np_name}({len(sp)}段) / {nn_name}({len(sn)}段)",
            })
            continue
        if skew > max_skew:
            rec = {
                "severity": "BLOCK" if strict_skew else "WARN",
                "code": "PCB.DIFF.LENGTH_SKEW",
                "detail": f"差分对 {pname} 长度差 {skew}mm ({len_p} vs {len_n}mm) > 容差 {max_skew}mm",
            }
            (violations if strict_skew else warnings).append(rec)
        if gap_p90 is not None and gap_p90 > max_gap:
            rec = {
                "severity": "BLOCK" if strict_skew else "WARN",
                "code": "PCB.DIFF.COUPLING_GAP",
                "detail": f"差分对 {pname} 耦合中心距 P90={gap_p90}mm (max={gap_max}mm) > 紧耦合上限 {max_gap}mm（建议成对贴紧并行走线）",
            }
            (violations if strict_skew else warnings).append(rec)
        if abs(vp - vn) > max_vdiff:
            warnings.append({
                "severity": "WARN",
                "code": "PCB.DIFF.VIA_ASYMMETRY",
                "detail": f"差分对 {pname} 换层过孔不对称：{np_name}({vp}颗) vs {nn_name}({vn}颗)，差值 {abs(vp - vn)} > {max_vdiff}",
            })
        if wp is not None and wn is not None and abs(wp - wn) > w_tol:
            warnings.append({
                "severity": "WARN",
                "code": "PCB.DIFF.WIDTH_MISMATCH",
                "detail": f"差分对 {pname} 最小线宽不一致：{np_name}({wp}mm) vs {nn_name}({wn}mm)",
            })

    overall = "BLOCK" if violations else ("PASS_WITH_WARN" if warnings else "PASS")
    return {
        "overall": overall,
        "pair_count": len(results),
        "violation_count": len(violations),
        "warning_count": len(warnings),
        "results": results,
        "violations": violations,
        "warnings": warnings,
    }


def _norm_box(bb, scale):
    if isinstance(bb, list) and len(bb) == 4 and all(_is_num(v) for v in bb):
        x0, y0, x1, y1 = (float(v) * scale for v in bb)
        return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
    return None


def check_component_overlaps(comp_data, pcfg=None):
    """零配置全板器件全包络防重叠与板框越界硬守卫（PC-08）。"""
    if pcfg is None:
        pcfg = load_placement_rules()
    if not isinstance(comp_data, dict) or not isinstance(comp_data.get("components"), list):
        raise ValueError("器件输入缺少 components 数组")
    unit = comp_data.get("unit", "pcb_mil")
    if unit not in ("pcb_mil", "mm"):
        raise ValueError(f"不支持的坐标单位：{unit}（仅支持 pcb_mil 或 mm）")
    scale = 0.0254 if unit == "pcb_mil" else 1.0

    ov_tol = float(pcfg["component_overlap_tol_mm"])
    tight_warn = float(pcfg["min_component_clearance_warn_mm"])
    out_tol = float(pcfg["board_outline_out_tol_mm"])
    edge_warn = float(pcfg["board_edge_warn_mm"])

    parsed = []
    seen_refs = set()
    missing_bbox = []
    for idx, c in enumerate(comp_data["components"]):
        if not isinstance(c, dict) or not isinstance(c.get("ref"), str) or not c["ref"].strip():
            raise ValueError(f"components[{idx}] 缺少有效 ref")
        ref = c["ref"].strip()
        if ref in seen_refs:
            raise ValueError(f"components 中存在重复位号：{ref}")
        seen_refs.add(ref)
        bb = _norm_box(c.get("bbox"), scale)
        pbb = _norm_box(c.get("pad_bbox"), scale)
        if bb is not None and pbb is not None:
            bb = (min(bb[0], pbb[0]), min(bb[1], pbb[1]), max(bb[2], pbb[2]), max(bb[3], pbb[3]))
        elif bb is None and pbb is not None:
            bb = pbb
        if bb is None:
            missing_bbox.append(ref)
            continue
        lyr = c.get("layer")
        layer = int(lyr) if isinstance(lyr, (int, float)) and not isinstance(lyr, bool) else 1
        parsed.append({"ref": ref, "layer": layer, "bbox": bb, "pad_bbox": pbb})

    if comp_data["components"] and not parsed:
        raise ValueError(f"器件列表缺少有效全包络 bbox，无法判定重叠（缺 bbox：{missing_bbox[:5]}）")

    violations = []
    warnings = []
    overlap_cnt = 0
    pad_overlap_cnt = 0
    out_cnt = 0
    min_gap_mm = None

    if bool(pcfg.get("check_component_overlap", True)):
        for i in range(len(parsed)):
            a = parsed[i]
            a0, a1, a2, a3 = a["bbox"]
            for j in range(i + 1, len(parsed)):
                b = parsed[j]
                if a["layer"] != b["layer"]:
                    continue
                b0, b1, b2, b3 = b["bbox"]
                ox = min(a2, b2) - max(a0, b0)
                oy = min(a3, b3) - max(a1, b1)
                if ox > ov_tol and oy > ov_tol:
                    overlap_cnt += 1
                    pad_hit = False
                    if a["pad_bbox"] is not None and b["pad_bbox"] is not None:
                        pa0, pa1, pa2, pa3 = a["pad_bbox"]
                        pb0, pb1, pb2, pb3 = b["pad_bbox"]
                        if (min(pa2, pb2) - max(pa0, pb0)) > ov_tol and (min(pa3, pb3) - max(pa1, pb1)) > ov_tol:
                            pad_hit = True
                            pad_overlap_cnt += 1
                    tag = "焊盘区直接叠压" if pad_hit else "全包络/本体丝印重叠"
                    violations.append({
                        "severity": "BLOCK",
                        "code": "PCB.PLACE.COMPONENT_OVERLAP",
                        "layer": a["layer"],
                        "ref_a": a["ref"],
                        "ref_b": b["ref"],
                        "overlap_w_mm": round(ox, 3),
                        "overlap_h_mm": round(oy, 3),
                        "pad_overlap": pad_hit,
                        "detail": f"层 {a['layer']} 器件 {a['ref']} ↔ {b['ref']} 发生{tag}（重叠 {ox:.2f} × {oy:.2f} mm）",
                    })
                    min_gap_mm = 0.0
                else:
                    dx = max(0.0, a0 - b2, b0 - a2)
                    dy = max(0.0, a1 - b3, b1 - a3)
                    gap = math.hypot(dx, dy)
                    if min_gap_mm is None or gap < min_gap_mm:
                        min_gap_mm = gap
                    if gap < tight_warn:
                        warnings.append({
                            "severity": "WARN",
                            "code": "PCB.PLACE.TIGHT_CLEARANCE",
                            "layer": a["layer"],
                            "ref_a": a["ref"],
                            "ref_b": b["ref"],
                            "clearance_mm": round(gap, 3),
                            "min_warn_mm": tight_warn,
                            "detail": f"层 {a['layer']} 器件 {a['ref']} ↔ {b['ref']} 全包络净距仅 {gap:.3f}mm < {tight_warn:.2f}mm（防贴片吸嘴干涉/连锡）",
                        })

    if bool(pcfg.get("check_board_outline", True)):
        bcir = comp_data.get("board_circle")
        bbox_board = _norm_box(comp_data.get("board_bbox"), scale)
        has_circle = (
            isinstance(bcir, dict)
            and _is_num(bcir.get("cx"))
            and _is_num(bcir.get("cy"))
            and _is_num(bcir.get("r"))
            and float(bcir["r"]) > 0.0
        )
        for a in parsed:
            a0, a1, a2, a3 = a["bbox"]
            if has_circle:
                cx, cy, rad = float(bcir["cx"]) * scale, float(bcir["cy"]) * scale, float(bcir["r"]) * scale
                max_r = max(math.hypot(px - cx, py - cy) for px in (a0, a2) for py in (a1, a3))
                margin = rad - max_r
            elif bbox_board is not None:
                bx0, by0, bx1, by1 = bbox_board
                margin = min(a0 - bx0, bx1 - a2, a1 - by0, by1 - a3)
            else:
                continue
            if margin < -out_tol:
                out_cnt += 1
                violations.append({
                    "severity": "BLOCK",
                    "code": "PCB.PLACE.OUT_OF_BOARD",
                    "layer": a["layer"],
                    "ref": a["ref"],
                    "overhang_mm": round(-margin, 3),
                    "detail": f"器件 {a['ref']} 全包络超出板框 {-margin:.2f}mm（> 容差 {out_tol:.2f}mm）",
                })
            elif margin < edge_warn:
                warnings.append({
                    "severity": "WARN",
                    "code": "PCB.PLACE.NEAR_BOARD_EDGE",
                    "layer": a["layer"],
                    "ref": a["ref"],
                    "edge_margin_mm": round(margin, 3),
                    "warn_mm": edge_warn,
                    "detail": f"器件 {a['ref']} 全包络距板边仅 {margin:.2f}mm < {edge_warn:.2f}mm（若非贴边接插件请内缩防铣边伤件）",
                })

    # 致命焊盘叠压优先排前，便于审阅区分真实短路与丝印/外框紧贴
    violations.sort(key=lambda v: (0 if v.get("pad_overlap") else (1 if v.get("code") == "PCB.PLACE.COMPONENT_OVERLAP" else 2)))
    body_overlap_cnt = overlap_cnt - pad_overlap_cnt
    overall = "BLOCK" if violations else ("PASS_WITH_WARN" if warnings else "PASS")
    return {
        "overall": overall,
        "component_count": len(parsed),
        "missing_bbox_count": len(missing_bbox),
        "overlap_count": overlap_cnt,
        "pad_overlap_count": pad_overlap_cnt,
        "body_envelope_overlap_count": body_overlap_cnt,
        "out_of_board_count": out_cnt,
        "min_clearance_mm": round(min_gap_mm, 3) if min_gap_mm is not None else None,
        "violation_count": len(violations),
        "warning_count": len(warnings),
        "violations": violations,
        "warnings": warnings,
    }


def check_placement_constraints(comp_data, rules_data):
    """按声明的 near(<=max_mm) / apart(>=min_mm) 规则确定性校验器件布局距离。"""
    if not isinstance(comp_data, dict) or not isinstance(comp_data.get("components"), list):
        raise ValueError("器件输入缺少 components 数组")
    if not isinstance(rules_data, dict) or not isinstance(rules_data.get("rules"), list) or not rules_data["rules"]:
        raise ValueError("布局约束缺少非空 rules 数组")
    if rules_data.get("_example_only") is True:
        raise ValueError("检测到未修改的示例模板(_example_only=true)：请替换为本项目实际器件与实算距离后移除 _example_only 标记")
    unit = comp_data.get("unit", "pcb_mil")
    if unit not in ("pcb_mil", "mm"):
        raise ValueError(f"不支持的坐标单位：{unit}（仅支持 pcb_mil 或 mm）")
    scale = 0.0254 if unit == "pcb_mil" else 1.0

    by_ref = {}
    bbox_by_ref = {}
    for idx, c in enumerate(comp_data["components"]):
        if not isinstance(c, dict) or not isinstance(c.get("ref"), str) or not c["ref"].strip():
            raise ValueError(f"components[{idx}] 缺少有效 ref")
        if not (_is_num(c.get("x")) and _is_num(c.get("y"))):
            raise ValueError(f"components[{idx}] ({c['ref']}) 缺少有效 x/y")
        ref = c["ref"].strip()
        if ref in by_ref:
            raise ValueError(f"components 中存在重复位号：{ref}")
        by_ref[ref] = (float(c["x"]) * scale, float(c["y"]) * scale)
        bb = c.get("bbox")
        if isinstance(bb, list) and len(bb) == 4 and all(_is_num(v) for v in bb):
            x0, y0, x1, y1 = (float(v) * scale for v in bb)
            bbox_by_ref[ref] = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))

    results = []
    violations = []
    metric_fallback_warnings = []
    for idx, r in enumerate(rules_data["rules"]):
        if not isinstance(r, dict):
            raise ValueError(f"rules[{idx}] 不是对象")
        rid = str(r.get("id") or f"PLACE_{idx}")
        rtype = r.get("type")
        ra, rb = str(r.get("ref_a") or "").strip(), str(r.get("ref_b") or "").strip()
        if rtype not in ("near", "apart") or not ra or not rb:
            raise ValueError(f"规则 {rid} 必须包含 type=near|apart 与 ref_a/ref_b")
        if ra not in by_ref or rb not in by_ref:
            miss = [x for x in (ra, rb) if x not in by_ref]
            raise ValueError(f"规则 {rid} 引用的位号不存在：{miss}")
        req_metric = r.get("metric")
        has_both_bbox = (ra in bbox_by_ref) and (rb in bbox_by_ref)
        if req_metric == "bbox_edge" and not has_both_bbox:
            miss_bb = [x for x in (ra, rb) if x not in bbox_by_ref]
            raise ValueError(f"规则 {rid} 显式要求 metric=bbox_edge，但输入缺少 BBox：{miss_bb}")
        use_bbox = (req_metric != "center") and has_both_bbox
        if use_bbox:
            a0, a1, a2, a3 = bbox_by_ref[ra]
            b0, b1, b2, b3 = bbox_by_ref[rb]
            dx = max(0.0, a0 - b2, b0 - a2)
            dy = max(0.0, a1 - b3, b1 - a3)
            dist_mm = math.hypot(dx, dy)
            metric = "bbox_edge"
        else:
            dist_mm = math.hypot(by_ref[ra][0] - by_ref[rb][0], by_ref[ra][1] - by_ref[rb][1])
            metric = "center"
            if req_metric != "center":
                metric_fallback_warnings.append(f"{rid}({ra}↔{rb}) 缺实测 BBox，自动退化为中心距(center)核算")
        if rtype == "near":
            lim = r.get("max_mm")
            if not _is_num(lim) or float(lim) <= 0.0:
                raise ValueError(f"规则 {rid} (near) 缺少正数 max_mm")
            ok = dist_mm <= float(lim)
            code = "PCB.PLACE.TOO_FAR"
            detail = f"{ra}↔{rb} 实测 {dist_mm:.2f}mm > 上限 {float(lim):.2f}mm"
        else:
            lim = r.get("min_mm")
            if not _is_num(lim) or float(lim) <= 0.0:
                raise ValueError(f"规则 {rid} (apart) 缺少正数 min_mm")
            ok = dist_mm >= float(lim)
            code = "PCB.PLACE.TOO_CLOSE"
            detail = f"{ra}↔{rb} 实测 {dist_mm:.2f}mm < 下限 {float(lim):.2f}mm"
        row = {
            "id": rid,
            "type": rtype,
            "ref_a": ra,
            "ref_b": rb,
            "metric": metric,
            "dist_mm": round(dist_mm, 3),
            "limit_mm": float(lim),
            "status": "PASS" if ok else "BLOCK",
            "reason": str(r.get("reason") or ""),
        }
        results.append(row)
        if not ok:
            violations.append({"severity": "BLOCK", "code": code, "id": rid, "detail": detail})

    out = {
        "overall": "BLOCK" if violations else "PASS",
        "rule_count": len(results),
        "violation_count": len(violations),
        "results": results,
        "violations": violations,
    }
    if metric_fallback_warnings:
        out["metric_fallback_warnings"] = metric_fallback_warnings
    return out


def _track_width_mm(obj):
    if _is_num(obj.get("width_mm")) and float(obj["width_mm"]) > 0.0:
        return float(obj["width_mm"])
    if _is_num(obj.get("width_mil")) and float(obj["width_mil"]) > 0.0:
        return float(obj["width_mil"]) * 0.0254
    return None


def _track_length_mm(obj, coord_scale):
    vals = (obj.get("x1"), obj.get("y1"), obj.get("x2"), obj.get("y2"))
    if all(_is_num(v) for v in vals):
        return math.hypot(float(vals[2]) - float(vals[0]), float(vals[3]) - float(vals[1])) * coord_scale
    return None


def _cluster_via_sizes(pts_mm, radius_mm):
    """按空间距离聚类过孔，返回各换层簇的过孔数量列表（防全板零散单孔凑数）。"""
    n = len(pts_mm)
    if n == 0:
        return []
    visited = [False] * n
    sizes = []
    for i in range(n):
        if visited[i]:
            continue
        q = [i]
        visited[i] = True
        cnt = 0
        while q:
            cur = q.pop()
            cnt += 1
            cx, cy = pts_mm[cur]
            for j in range(n):
                if not visited[j] and math.hypot(pts_mm[j][0] - cx, pts_mm[j][1] - cy) <= radius_mm:
                    visited[j] = True
                    q.append(j)
        sizes.append(cnt)
    return sizes


def check_power_widths(routing_data, rules_data, cfg):
    """布线后电源/大电流网络最小线宽与并联过孔簇语义审计（支持铺铜供电、短辅助支路声明与空间聚类）。"""
    if not isinstance(routing_data, dict):
        raise ValueError("布线输入必须为 JSON 对象")
    if not isinstance(rules_data, dict) or not isinstance(rules_data.get("nets"), list) or not rules_data["nets"]:
        raise ValueError("电源线宽规则缺少非空 nets 数组")
    if rules_data.get("_example_only") is True:
        raise ValueError("检测到未修改的示例模板(_example_only=true)：请按 hw_calc.py 实算值填写本项目电源网络后移除 _example_only 标记")
    tol_mm = float(cfg["power_width_tol_mm"])
    cluster_r_mm = float(cfg["power_via_cluster_radius_mm"])
    min_via_drill_mm = float(cfg["power_via_min_drill_mm"])
    unit = routing_data.get("unit", "pcb_mil")
    coord_scale = 1.0 if unit == "mm" else 0.0254
    tracks = routing_data.get("tracks", []) or []
    polylines = routing_data.get("polylines", []) or []
    pours = routing_data.get("pours", []) or []
    if not isinstance(tracks, list) or not isinstance(polylines, list) or not isinstance(pours, list):
        raise ValueError("tracks / polylines / pours 必须为数组")

    by_net = defaultdict(list)
    for idx, t in enumerate(tracks):
        if isinstance(t, dict) and str(t.get("net") or "").strip():
            by_net[str(t["net"]).strip()].append((
                str(t.get("id") or f"T_{idx}"),
                t.get("layer"),
                _track_width_mm(t),
                _track_length_mm(t, coord_scale),
            ))
    for idx, pl in enumerate(polylines):
        if isinstance(pl, dict) and str(pl.get("net") or "").strip():
            segs = _expand_polyline(pl) if ("points" in pl or "raw_polygon" in pl) else []
            plen = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in segs) * coord_scale if segs else None
            by_net[str(pl["net"]).strip()].append((
                str(pl.get("id") or f"P_{idx}"),
                pl.get("layer"),
                _track_width_mm(pl),
                plen,
            ))

    pours_by_net = defaultdict(int)
    for pr in pours:
        if isinstance(pr, dict) and str(pr.get("net") or "").strip():
            pours_by_net[str(pr["net"]).strip()] += 1

    has_via_field = ("via_centers" in routing_data and routing_data["via_centers"] is not None) or (
        "vias" in routing_data and routing_data["vias"] is not None
    )
    via_list = routing_data.get("via_centers") if routing_data.get("via_centers") is not None else routing_data.get("vias")
    if has_via_field and not isinstance(via_list, list):
        raise ValueError("via_centers / vias 必须为数组")
    vias_by_net = defaultdict(list)
    for v in (via_list or []):
        if isinstance(v, dict) and str(v.get("net") or "").strip():
            v_net = str(v["net"]).strip()
            vx, vy = v.get("x"), v.get("y")
            pt_mm = (float(vx) * coord_scale, float(vy) * coord_scale) if (_is_num(vx) and _is_num(vy)) else None
            vdia = None
            if _is_num(v.get("hole_dia_mm")) and float(v["hole_dia_mm"]) > 0.0:
                vdia = float(v["hole_dia_mm"])
            elif _is_num(v.get("hole_dia_mil")) and float(v["hole_dia_mil"]) > 0.0:
                vdia = float(v["hole_dia_mil"]) * 0.0254
            vias_by_net[v_net].append((pt_mm, vdia))

    violations = []
    warnings = []
    checked = []
    for idx, spec in enumerate(rules_data["nets"]):
        if not isinstance(spec, dict) or not str(spec.get("net") or "").strip():
            raise ValueError(f"nets[{idx}] 缺少有效 net 名称")
        net = str(spec["net"]).strip()
        req = spec.get("min_width_mm")
        if not _is_num(req) or float(req) <= 0.0:
            raise ValueError(f"网络 {net} 缺少正数 min_width_mm")
        req_mm = float(req)
        req_vias = spec.get("min_vias")
        if req_vias is not None:
            if isinstance(req_vias, bool) or not isinstance(req_vias, int) or req_vias < 1:
                raise ValueError(f"网络 {net} 的 min_vias 必须为正整数")
            if not has_via_field:
                raise ValueError(f"规则为网络 {net} 声明了 min_vias={req_vias}，但输入数据缺少 via_centers/vias 字段（NEEDS_EVIDENCE）")
        allow_branch_len = spec.get("allow_branch_max_len_mm")
        if allow_branch_len is not None and (not _is_num(allow_branch_len) or float(allow_branch_len) <= 0.0):
            raise ValueError(f"网络 {net} 的 allow_branch_max_len_mm 必须为正数")
        branch_min_w = spec.get("branch_min_width_mm")
        if branch_min_w is not None and (not _is_num(branch_min_w) or float(branch_min_w) <= 0.0):
            raise ValueError(f"网络 {net} 的 branch_min_width_mm 必须为正数")
        allow_pour = bool(spec.get("allow_pour", True))

        items = by_net.get(net, [])
        pour_cnt = pours_by_net.get(net, 0)
        via_entries = vias_by_net.get(net, [])
        via_cnt = len(via_entries)
        net_bad = False
        if not items:
            if allow_pour and pour_cnt > 0:
                min_w = None
                warnings.append({
                    "severity": "WARN",
                    "code": "PCB.POWER.POUR_ONLY",
                    "net": net,
                    "pour_count": pour_cnt,
                    "detail": f"电源网络 {net} 通过 {pour_cnt} 个铺铜区域连接（无独立走线），请人工复核铜桥瓶颈与热焊盘支臂宽度",
                })
            else:
                net_bad = True
                violations.append({
                    "severity": "BLOCK",
                    "code": "PCB.POWER.NET_UNROUTED",
                    "net": net,
                    "detail": f"声明的电源/大电流网络 {net} 未找到任何铜层走线" + ("或铺铜" if allow_pour else ""),
                })
                min_w = None
        else:
            widths = []
            for tid, layer, w_mm, seg_len_mm in items:
                if w_mm is None:
                    raise ValueError(f"网络 {net} 的图元 {tid} 缺少线宽字段 width_mm/width_mil")
                widths.append(w_mm)
                if w_mm + tol_mm < req_mm:
                    is_short_branch = (
                        allow_branch_len is not None
                        and seg_len_mm is not None
                        and seg_len_mm <= float(allow_branch_len) + tol_mm
                        and (branch_min_w is None or w_mm + tol_mm >= float(branch_min_w))
                    )
                    if is_short_branch:
                        warnings.append({
                            "severity": "WARN",
                            "code": "PCB.POWER.THIN_BRANCH",
                            "net": net,
                            "id": tid,
                            "layer": layer,
                            "measured_mm": round(w_mm, 4),
                            "length_mm": round(seg_len_mm, 3),
                            "required_min_mm": req_mm,
                            "detail": f"电源网络 {net} 短支路/进脚缩颈 {tid}(层 {layer}) 宽 {w_mm:.3f}mm / 长 {seg_len_mm:.2f}mm（已按声明允许 ≤{float(allow_branch_len):.1f}mm 辅助支路，须确认非主功率干线）",
                        })
                    else:
                        net_bad = True
                        violations.append({
                            "severity": "BLOCK",
                            "code": "PCB.POWER.TRACE_TOO_THIN",
                            "net": net,
                            "id": tid,
                            "layer": layer,
                            "measured_mm": round(w_mm, 4),
                            "required_min_mm": req_mm,
                            "detail": f"电源网络 {net} 图元 {tid}(层 {layer}) 线宽 {w_mm:.3f}mm < 要求 {req_mm:.3f}mm",
                        })
            min_w = min(widths)
        min_cluster_vias = None
        if req_vias is not None:
            if via_cnt < req_vias:
                net_bad = True
                violations.append({
                    "severity": "BLOCK",
                    "code": "PCB.POWER.VIA_TOO_FEW",
                    "net": net,
                    "measured_vias": via_cnt,
                    "required_min_vias": req_vias,
                    "detail": f"电源网络 {net} 换层/并联过孔仅 {via_cnt} 个 < 要求 {req_vias} 个（防单过孔载流瓶颈）",
                })
            else:
                pts_mm = [pt for pt, _d in via_entries if pt is not None]
                if len(pts_mm) == via_cnt and pts_mm:
                    c_sizes = _cluster_via_sizes(pts_mm, cluster_r_mm)
                    min_cluster_vias = min(c_sizes)
                    if min_cluster_vias < req_vias:
                        net_bad = True
                        violations.append({
                            "severity": "BLOCK",
                            "code": "PCB.POWER.VIA_CLUSTER_TOO_FEW",
                            "net": net,
                            "measured_vias": via_cnt,
                            "cluster_sizes": c_sizes,
                            "min_cluster_vias": min_cluster_vias,
                            "required_min_vias": req_vias,
                            "detail": f"电源网络 {net} 虽共 {via_cnt} 颗过孔，但存在局部换层簇仅 {min_cluster_vias} 颗 < 要求 {req_vias} 颗（聚类半径 {cluster_r_mm}mm，簇分布 {c_sizes}）",
                        })
            small_drills = [d for _pt, d in via_entries if d is not None and d + tol_mm < min_via_drill_mm]
            if small_drills:
                warnings.append({
                    "severity": "WARN",
                    "code": "PCB.POWER.VIA_DRILL_SMALL",
                    "net": net,
                    "min_drill_mm": round(min(small_drills), 4),
                    "detail": f"电源网络 {net} 含小孔径过孔（最小 {min(small_drills):.2f}mm < {min_via_drill_mm}mm），须用 hw_calc.py via-current --drill-mm 复核单孔载流",
                })
        row = {
            "net": net,
            "required_min_mm": req_mm,
            "track_count": len(items),
            "pour_count": pour_cnt,
            "min_measured_mm": round(min_w, 4) if min_w is not None else None,
            "status": "BLOCK" if net_bad else "PASS",
        }
        if req_vias is not None:
            row["required_min_vias"] = req_vias
            row["via_count"] = via_cnt
            if min_cluster_vias is not None:
                row["min_cluster_vias"] = min_cluster_vias
        checked.append(row)

    overall = "BLOCK" if violations else ("PASS_WITH_WARN" if warnings else "PASS")
    return {
        "overall": overall,
        "net_count": len(checked),
        "violation_count": len(violations),
        "warning_count": len(warnings),
        "nets": checked,
        "violations": violations,
        "warnings": warnings,
    }


def render_board_svg(board_data, layers=None):
    """纯标准库离线分层 SVG 预览渲染：从 snapshot-board 或布线 JSON 生成可直观检视的矢量图。"""
    if not isinstance(board_data, dict):
        raise ValueError("渲染输入必须为 JSON 对象")
    unit = board_data.get("unit", "pcb_mil")
    scale = 1.0 if unit == "mm" else 0.0254
    layer_filter = set(layers) if layers else None

    xs, ys = [], []
    tracks = board_data.get("tracks") or []
    pads = board_data.get("pad_centers") or []
    vias = board_data.get("via_centers") or []
    comps = board_data.get("components") or []
    for t in tracks:
        if isinstance(t, dict) and all(_is_num(t.get(k)) for k in ("x1", "y1", "x2", "y2")):
            xs.extend((float(t["x1"]) * scale, float(t["x2"]) * scale))
            ys.extend((float(t["y1"]) * scale, float(t["y2"]) * scale))
    for p in pads:
        if isinstance(p, dict) and _is_num(p.get("x")) and _is_num(p.get("y")):
            xs.append(float(p["x"]) * scale)
            ys.append(float(p["y"]) * scale)
    for v in vias:
        if isinstance(v, dict) and _is_num(v.get("x")) and _is_num(v.get("y")):
            xs.append(float(v["x"]) * scale)
            ys.append(float(v["y"]) * scale)
    for c in comps:
        bb = c.get("bbox") if isinstance(c, dict) else None
        if isinstance(bb, list) and len(bb) == 4 and all(_is_num(z) for z in bb):
            xs.extend((float(bb[0]) * scale, float(bb[2]) * scale))
            ys.extend((float(bb[1]) * scale, float(bb[3]) * scale))
    if not xs or not ys:
        raise ValueError("快照中缺少可渲染的几何坐标（tracks/pad_centers/via_centers/components 均为空）")

    pad_margin = 3
    min_x, max_x = min(xs) - pad_margin, max(xs) + pad_margin
    min_y, max_y = min(ys) - pad_margin, max(ys) + pad_margin
    w_mm = max(10, max_x - min_x)
    h_mm = max(10, max_y - min_y)

    def sx(x_mm):
        return round(x_mm - min_x, 3)

    def sy(y_mm):
        return round(max_y - y_mm, 3)

    def esc(s):
        return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")

    layer_color = {1: "#e03e2d", 2: "#2b6cb0"}
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w_mm:.3f} {h_mm:.3f}" width="{min(1600, max(600, int(w_mm * 12)))}" height="{min(1200, max(450, int(h_mm * 12)))}">',
        f'<rect x="0" y="0" width="{w_mm:.3f}" height="{h_mm:.3f}" fill="#14171c"/>',
        '<g id="components" stroke="#718096" stroke-width="0.12" fill="none">',
    ]
    for c in comps:
        if not isinstance(c, dict):
            continue
        bb = c.get("bbox")
        ref = esc(c.get("ref") or "")
        if isinstance(bb, list) and len(bb) == 4 and all(_is_num(z) for z in bb):
            x0, x1 = min(float(bb[0]), float(bb[2])) * scale, max(float(bb[0]), float(bb[2])) * scale
            y0, y1 = min(float(bb[1]), float(bb[3])) * scale, max(float(bb[1]), float(bb[3])) * scale
            parts.append(f'<rect x="{sx(x0)}" y="{sy(y1)}" width="{round(x1 - x0, 3)}" height="{round(y1 - y0, 3)}" stroke-dasharray="0.4,0.3"/>')
            if ref:
                parts.append(f'<text x="{sx((x0 + x1) / 2)}" y="{sy((y0 + y1) / 2)}" fill="#cbd5e0" font-size="1.1" text-anchor="middle" dominant-baseline="central" stroke="none">{ref}</text>')
    parts.append("</g>")

    parts.append('<g id="tracks" stroke-linecap="round">')
    for t in tracks:
        if not isinstance(t, dict) or not all(_is_num(t.get(k)) for k in ("x1", "y1", "x2", "y2")):
            continue
        ly = int(t.get("layer") or 1)
        if layer_filter and ly not in layer_filter:
            continue
        col = layer_color.get(ly, "#dd6b20")
        tw = _track_width_mm(t) or (1 / 5)
        parts.append(
            f'<line x1="{sx(float(t["x1"]) * scale)}" y1="{sy(float(t["y1"]) * scale)}" '
            f'x2="{sx(float(t["x2"]) * scale)}" y2="{sy(float(t["y2"]) * scale)}" '
            f'stroke="{col}" stroke-width="{round(max(2 / 25, tw), 3)}" stroke-opacity="0.85"/>'
        )
    parts.append("</g>")

    parts.append('<g id="pads">')
    for p in pads:
        if not isinstance(p, dict) or not (_is_num(p.get("x")) and _is_num(p.get("y"))):
            continue
        ly = int(p.get("layer") or 1)
        if layer_filter and ly != 12 and ly not in layer_filter:
            continue
        px, py = float(p["x"]) * scale, float(p["y"]) * scale
        pw = float(p["width_mm"]) if _is_num(p.get("width_mm")) else (float(p["width_mil"]) * 0.0254 if _is_num(p.get("width_mil")) else 3 / 5)
        ph = float(p["height_mm"]) if _is_num(p.get("height_mm")) else (float(p["height_mil"]) * 0.0254 if _is_num(p.get("height_mil")) else 3 / 5)
        col = "#ecc94b" if p.get("is_th") or ly == 12 else layer_color.get(ly, "#a0aec0")
        parts.append(f'<rect x="{sx(px - pw / 2)}" y="{sy(py + ph / 2)}" width="{round(max(1 / 5, pw), 3)}" height="{round(max(1 / 5, ph), 3)}" fill="{col}" fill-opacity="0.8"/>')
    parts.append("</g>")

    parts.append('<g id="vias">')
    for v in vias:
        if not isinstance(v, dict) or not (_is_num(v.get("x")) and _is_num(v.get("y"))):
            continue
        vx, vy = float(v["x"]) * scale, float(v["y"]) * scale
        od = float(v["outer_dia_mm"]) if _is_num(v.get("outer_dia_mm")) else (float(v["outer_dia_mil"]) * 0.0254 if _is_num(v.get("outer_dia_mil")) else 1 / 2)
        hd = float(v["hole_dia_mm"]) if _is_num(v.get("hole_dia_mm")) else (float(v["hole_dia_mil"]) * 0.0254 if _is_num(v.get("hole_dia_mil")) else 1 / 4)
        parts.append(f'<circle cx="{sx(vx)}" cy="{sy(vy)}" r="{round(od / 2, 3)}" fill="#d69e2e"/>')
        parts.append(f'<circle cx="{sx(vx)}" cy="{sy(vy)}" r="{round(hd / 2, 3)}" fill="#14171c"/>')
    parts.append("</g></svg>\n")
    return "\n".join(parts)


def _norm_bbox4(b):
    if isinstance(b, (list, tuple)) and len(b) == 4 and all(_is_num(v) for v in b):
        return (min(float(b[0]), float(b[2])), min(float(b[1]), float(b[3])),
                max(float(b[0]), float(b[2])), max(float(b[1]), float(b[3])))
    if isinstance(b, dict) and all(_is_num(b.get(k)) for k in ("minX", "minY", "maxX", "maxY")):
        return (min(float(b["minX"]), float(b["maxX"])), min(float(b["minY"]), float(b["maxY"])),
                max(float(b["minX"]), float(b["maxX"])), max(float(b["minY"]), float(b["maxY"])))
    return None


def _bbox_overlap_depth(b1, b2):
    if not b1 or not b2:
        return 0.0
    ox = min(b1[2], b2[2]) - max(b1[0], b2[0])
    oy = min(b1[3], b2[3]) - max(b1[1], b2[1])
    return min(ox, oy) if (ox > 0.0 and oy > 0.0) else 0.0


def _pad_bbox_mil(pd, default_half):
    x, y = pd.get("x"), pd.get("y")
    if not (_is_num(x) and _is_num(y)):
        return None
    w = pd.get("width_mil")
    h = pd.get("height_mil")
    if _is_num(w) and _is_num(h) and float(w) > 0.0 and float(h) > 0.0:
        rad = math.radians(float(pd.get("rotation") or 0))
        ca, sa = abs(math.cos(rad)), abs(math.sin(rad))
        hw = (float(w) * ca + float(h) * sa) / 2
        hh = (float(w) * sa + float(h) * ca) / 2
    else:
        hw = float(default_half)
        hh = float(default_half)
    return (float(x) - hw, float(y) - hh, float(x) + hw, float(y) + hh)


def check_silkscreen(raw, silk_cfg):
    """审计 PCB 丝印位号朝向、线宽/字高、压焊盘/互压遮挡与连接器引脚丝印标注。"""
    if not isinstance(raw, dict):
        raise ValueError("输入必须是全板快照或丝印 JSON 对象")
    allowed_rots = {int(r) % 360 for r in silk_cfg["allowed_designator_rotations_deg"]}
    min_lw = float(silk_cfg["min_silk_line_width_mil"])
    min_fs = float(silk_cfg["min_silk_font_size_mil"])
    min_ov = float(silk_cfg["min_silk_overlap_mil"])
    def_pad_half = float(silk_cfg["default_pad_half_mil"])
    conn_prefixes = tuple(str(p).upper() for p in silk_cfg["connector_ref_prefixes"])

    silk_attrs = list(raw.get("silk_attrs") or [])
    silk_strings = list(raw.get("silk_strings") or [])
    pads = list(raw.get("pad_centers") or [])
    comps = list(raw.get("components") or [])

    warnings = []
    by_code = defaultdict(int)

    def _warn(code, detail, **extra):
        by_code[code] += 1
        item = {"severity": "WARN", "code": code, "detail": detail}
        item.update(extra)
        warnings.append(item)

    items = []
    for a in silk_attrs:
        val = str(a.get("val") or a.get("ref") or "")
        layer = int(a.get("layer") or 3)
        rot_raw = float(a.get("rotation") or 0)
        rot_norm = round(rot_raw) % 360
        lw = a.get("line_width_mil")
        fs = a.get("font_size_mil")
        bb = _norm_bbox4(a.get("bbox"))
        if rot_norm not in allowed_rots:
            _warn("PCB.SILK.DESIGNATOR_ORIENTATION",
                  f"位号 {val} 朝向 {rot_norm}° 不在允许集合 {sorted(allowed_rots)}（应统一 0° 水平正向）",
                  ref=val, rotation=rot_norm, layer=layer)
        if _is_num(lw) and float(lw) > 0.0 and float(lw) < min_lw:
            _warn("PCB.SILK.LINE_WIDTH_THIN",
                  f"位号 {val} 丝印线宽 {round(float(lw), 2)}mil < {min_lw}mil（制板易断字）",
                  ref=val, line_width_mil=float(lw), layer=layer)
        if _is_num(fs) and float(fs) > 0.0 and float(fs) < min_fs:
            _warn("PCB.SILK.FONT_TOO_SMALL",
                  f"位号 {val} 丝印字高 {round(float(fs), 1)}mil < {min_fs}mil（可读性差）",
                  ref=val, font_size_mil=float(fs), layer=layer)
        if bb:
            items.append({"kind": "attr", "label": val, "layer": layer, "bbox": bb})

    for s in silk_strings:
        txt = str(s.get("text") or "")
        layer = int(s.get("layer") or 3)
        lw = s.get("line_width_mil")
        fs = s.get("font_size_mil")
        bb = _norm_bbox4(s.get("bbox"))
        if _is_num(lw) and float(lw) > 0.0 and float(lw) < min_lw:
            _warn("PCB.SILK.LINE_WIDTH_THIN",
                  f"丝印文字 '{txt}' 线宽 {round(float(lw), 2)}mil < {min_lw}mil（制板易断字）",
                  text=txt, line_width_mil=float(lw), layer=layer)
        if _is_num(fs) and float(fs) > 0.0 and float(fs) < min_fs:
            _warn("PCB.SILK.FONT_TOO_SMALL",
                  f"丝印文字 '{txt}' 字高 {round(float(fs), 1)}mil < {min_fs}mil（可读性差）",
                  text=txt, font_size_mil=float(fs), layer=layer)
        if bb:
            items.append({"kind": "string", "label": txt, "layer": layer, "bbox": bb})

    # Silkscreen text-text overlap (same layer)
    for i in range(len(items)):
        it1 = items[i]
        for j in range(i + 1, len(items)):
            it2 = items[j]
            if it1["layer"] != it2["layer"]:
                continue
            ov = _bbox_overlap_depth(it1["bbox"], it2["bbox"])
            if ov > min_ov:
                _warn("PCB.SILK.OVERLAP_TEXT",
                      f"丝印 '{it1['label']}' 与 '{it2['label']}' 在层 {it1['layer']} 互压（重叠 {round(ov, 1)}mil）",
                      a=it1["label"], b=it2["label"], overlap_mil=round(ov, 2), layer=it1["layer"])

    # Silkscreen vs matching-side pad overlap
    pad_boxes = []
    for pd in pads:
        pb = _pad_bbox_mil(pd, def_pad_half)
        if pb:
            pad_boxes.append((pd, pb))
    for it in items:
        ly = it["layer"]
        for pd, pb in pad_boxes:
            pl = pd.get("layer")
            is_th = bool(pd.get("is_th")) or pl in (11, 12)
            if ly == 3 and not (is_th or pl == 1):
                continue
            if ly == 4 and not (is_th or pl == 2):
                continue
            ov = _bbox_overlap_depth(it["bbox"], pb)
            if ov > min_ov:
                net_s = str(pd.get("net") or "(无网)")
                _warn("PCB.SILK.OVERLAP_PAD",
                      f"丝印 '{it['label']}' 压盖焊盘（网络 {net_s}，重叠 {round(ov, 1)}mil）",
                      label=it["label"], net=net_s, overlap_mil=round(ov, 2), layer=ly)
                break

    # Connector pinout silkscreen presence check
    connectors = []
    for c in comps:
        ref = str(c.get("ref") or "").strip()
        up = ref.upper()
        for px in conn_prefixes:
            if up.startswith(px) and len(up) > len(px) and up[len(px)].isdigit():
                connectors.append(ref)
                break
    if connectors and not silk_strings:
        _warn("PCB.SILK.CONNECTOR_UNLABELED",
              f"板含连接器 {', '.join(sorted(connectors))} 但丝印层无任何引脚功能标注文字",
              connectors=sorted(connectors))

    # Numbered pin-legend strings (e.g. "1:GND 2:RST") must have matching visible pin numbers ("1","2",...) on the board
    legend_nums = set()
    standalone_nums = set()
    for s in silk_strings:
        txt = str(s.get("text") or "").strip()
        if txt.isdigit():
            standalone_nums.add(txt)
        for m in re.finditer(r"(?<![A-Za-z0-9_])(\d+)\s*:\s*[A-Za-z0-9_+\-]+", txt):
            legend_nums.add(m.group(1))
    if len(legend_nums) >= 2:
        missing_nums = sorted(legend_nums - standalone_nums, key=lambda v: int(v))
        if missing_nums:
            _warn("PCB.SILK.LEGEND_PIN_NUM_MISSING",
                  f"丝印使用编号图例（1:xxx 2:yyy）但连接器焊盘旁缺失逐针可见编号：{', '.join(missing_nums)}（须在焊盘外侧逐针对齐印出清晰编号，严禁孤儿图例）",
                  missing_pin_numbers=missing_nums)

    overall = "PASS" if not warnings else "PASS_WITH_WARN"
    return {
        "overall": overall,
        "counts": {
            "silk_attrs": len(silk_attrs),
            "silk_strings": len(silk_strings),
            "connectors": len(connectors),
        },
        "warning_count": len(warnings),
        "by_code": dict(sorted(by_code.items())),
        "warnings": warnings,
    }


def audit_pcb_all(
    board_data,
    baseline=None,
    placement_rules=None,
    power_rules=None,
    diff_rules=None,
    explicit_pairs=None,
    exempt_nets=None,
    allow_right_angle=False,
    with_jlc_dfm=False,
    routing_cfg=None,
    placement_cfg=None,
    silk_cfg=None,
):
    """P4 一键七维综合守卫：基于统一全板快照联动机械孔、防重叠、块级布局、布线、差分对、电源线宽与丝印。"""
    rcfg = routing_cfg if routing_cfg is not None else load_routing_rules()
    pcfg = placement_cfg if placement_cfg is not None else load_placement_rules()
    scfg = silk_cfg if silk_cfg is not None else load_silkscreen_rules()
    gates = {}
    reports = {}

    if baseline is not None:
        h_rep = verify_holes(baseline, board_data, rcfg)
        reports["verify_holes"] = h_rep
        gates["verify_holes"] = {
            "status": h_rep["overall"],
            "blocks": h_rep["issue_count"] if h_rep["overall"] == "BLOCK" else 0,
            "warnings": 0,
            "summary": f"机械孔 {h_rep['matched_count']}/{h_rep['baseline_count']}",
        }
    else:
        gates["verify_holes"] = {"status": "SKIPPED", "blocks": 0, "warnings": 0, "summary": "未传 --baseline"}

    ov_rep = check_component_overlaps(board_data, pcfg)
    reports["check_overlaps"] = ov_rep
    gates["check_overlaps"] = {
        "status": ov_rep["overall"],
        "blocks": ov_rep["violation_count"],
        "warnings": ov_rep["warning_count"],
        "summary": f"{ov_rep['component_count']} 颗器件（重叠 {ov_rep['overlap_count']} 对，出板框 {ov_rep['out_of_board_count']} 颗）",
    }

    if placement_rules is not None:
        pl_rep = check_placement_constraints(board_data, placement_rules)
        reports["check_placement"] = pl_rep
        gates["check_placement"] = {
            "status": pl_rep["overall"],
            "blocks": pl_rep["violation_count"],
            "warnings": 0,
            "summary": f"{pl_rep['rule_count']} 条块级约束（违例 {pl_rep['violation_count']}）",
        }
    else:
        gates["check_placement"] = {"status": "SKIPPED", "blocks": 0, "warnings": 0, "summary": "未传 --placement-rules"}

    rt_rep = check_routing_angles(board_data, rcfg, exempt_nets=exempt_nets, allow_right_angle=allow_right_angle)
    reports["check_routing"] = rt_rep
    gates["check_routing"] = {
        "status": rt_rep["overall"],
        "blocks": len(rt_rep.get("violations") or []),
        "warnings": len(rt_rep.get("warnings") or []),
        "summary": (
            f"{rt_rep['segment_count']} 段（锐角 {rt_rep['acute_angle_count']}/直角 {rt_rep['right_angle_count']}/"
            f"斜线 {rt_rep['non_45_angle_count']}/残线 {rt_rep['dangling_stub_count']}）"
        ),
    }

    dp_rep = check_diff_pairs(board_data, rcfg, rules_data=diff_rules, explicit_pairs=explicit_pairs)
    reports["check_diff_pairs"] = dp_rep
    gates["check_diff_pairs"] = {
        "status": dp_rep["overall"],
        "blocks": dp_rep["violation_count"],
        "warnings": dp_rep["warning_count"],
        "summary": f"{dp_rep['pair_count']} 对差分对（违例 {dp_rep['violation_count']}）",
    }

    if power_rules is not None:
        pw_rep = check_power_widths(board_data, power_rules, rcfg)
        reports["check_power_widths"] = pw_rep
        gates["check_power_widths"] = {
            "status": pw_rep["overall"],
            "blocks": pw_rep["violation_count"],
            "warnings": pw_rep.get("warning_count", 0),
            "summary": f"{pw_rep['net_count']} 个电源网（违例 {pw_rep['violation_count']}）",
        }
    else:
        gates["check_power_widths"] = {"status": "SKIPPED", "blocks": 0, "warnings": 0, "summary": "未传 --power-rules"}

    if with_jlc_dfm:
        gates["check_silkscreen"] = {
            "status": "SKIPPED",
            "blocks": 0,
            "warnings": 0,
            "summary": "已启用 --with-jlc-dfm：丝印距焊盘/距孔/线宽交由嘉立创 DFM 客户端检测，避免双口径冲突",
        }
    elif "silk_attrs" in board_data or "silk_strings" in board_data:
        sk_rep = check_silkscreen(board_data, scfg)
        reports["check_silkscreen"] = sk_rep
        gates["check_silkscreen"] = {
            "status": sk_rep["overall"],
            "blocks": 0,
            "warnings": sk_rep["warning_count"],
            "summary": f"位号 {sk_rep['counts']['silk_attrs']} / 文字 {sk_rep['counts']['silk_strings']}（WARN={sk_rep['warning_count']}）",
        }
    else:
        gates["check_silkscreen"] = {"status": "SKIPPED", "blocks": 0, "warnings": 0, "summary": "离线快照无丝印字段"}

    active_statuses = [g["status"] for g in gates.values() if g["status"] != "SKIPPED"]
    if "BLOCK" in active_statuses:
        overall = "BLOCK"
    elif "PASS_WITH_WARN" in active_statuses:
        overall = "PASS_WITH_WARN"
    else:
        overall = "PASS"
    return {
        "overall": overall,
        "block_count": sum(g["blocks"] for g in gates.values()),
        "warning_count": sum(g["warnings"] for g in gates.values()),
        "gates": gates,
        "reports": reports,
    }


def _fetch_live(js_template):
    res = bc.execute(js_template.replace("__PCB__", str(DOC_TYPE_PCB)))
    if not isinstance(res, dict):
        raise bc.BridgeError(f"CLI 返回值不是对象（{type(res).__name__}）")
    if res.get("docType") != DOC_TYPE_PCB:
        raise bc.BridgeError(f"当前文档类型={res.get('docType')}，不是 PCB")
    return res


def _write_json(path_str, payload, overwrite=False):
    p = Path(path_str)
    if p.exists() and not overwrite:
        raise ValueError(f"输出文件已存在，拒绝覆盖：{p}（如需覆盖请显式传 --overwrite）")
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def verify_frozen_board(
    baseline_snap,
    current_snap,
    mutable_nets=None,
    mutable_comps=None,
    pos_tol_mil=None,
    allow_low_speed_adjust=False,
    high_speed_patterns=None,
):
    """旧板增量改版冻结守卫（PC-12/PC-16）：校验未在 mutable 列表中的既有器件/走线/过孔 100% 未被误删或移位；
    启用 allow_low_speed_adjust=True 时，高速冻结网络仍强制 BLOCK，普通低速网络微调降级为 WARN 并列明清册。"""
    rcfg = load_routing_rules()
    if pos_tol_mil is None:
        pos_tol_mil = float(rcfg.get("frozen_pos_tol_mil") or 2)
    hs_pats = high_speed_patterns if high_speed_patterns is not None else (rcfg.get("high_speed_net_patterns") or [])
    hs_re = re.compile("(" + "|".join(str(p) for p in hs_pats if str(p)) + ")", re.IGNORECASE) if hs_pats else None

    def _is_high_speed_net(net_name):
        if not net_name or not hs_re:
            return False
        return bool(hs_re.search(str(net_name)))

    mut_nets = {str(x).strip() for x in (mutable_nets or []) if str(x).strip()}
    mut_comps = {str(x).strip() for x in (mutable_comps or []) if str(x).strip()}

    issues = []
    warnings = []
    # 1. 冻结器件坐标核验
    base_comps = {c.get("ref"): c for c in (baseline_snap.get("components") or []) if c.get("ref")}
    cur_comps = {c.get("ref"): c for c in (current_snap.get("components") or []) if c.get("ref")}
    frozen_comp_total = 0
    frozen_comp_ok = 0
    for ref, bc_item in base_comps.items():
        if ref in mut_comps:
            continue
        frozen_comp_total += 1
        cc_item = cur_comps.get(ref)
        if not cc_item:
            issues.append({"code": "PCB.FROZEN.COMP_DELETED", "ref": ref, "detail": f"冻结器件 {ref} 被误删"})
            continue
        dx = abs(float(bc_item.get("x") or 0) - float(cc_item.get("x") or 0))
        dy = abs(float(bc_item.get("y") or 0) - float(cc_item.get("y") or 0))
        if dx > pos_tol_mil or dy > pos_tol_mil or bc_item.get("layer") != cc_item.get("layer"):
            issues.append({
                "code": "PCB.FROZEN.COMP_MOVED",
                "ref": ref,
                "detail": f"冻结器件 {ref} 发生移位/换层（Δx={round(dx/MIL_PER_MM,3)}mm, Δy={round(dy/MIL_PER_MM,3)}mm）",
            })
        else:
            frozen_comp_ok += 1

    # 2. 冻结网络走线核验（支持 ID 精确匹配 + 同层同网同宽共线覆盖兼容 EDA 自动合并）
    def _pt_seg_d(px, py, x1, y1, x2, y2):
        dx, dy = x2 - x1, y2 - y1
        l2 = dx * dx + dy * dy
        if l2 < 1e-6:
            return math.hypot(px - x1, py - y1)
        t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
        return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))

    cur_lines_by_key = defaultdict(list)
    cur_line_ids = set()
    for l in (current_snap.get("lines") or current_snap.get("tracks") or []):
        lid = l.get("id")
        if lid:
            cur_line_ids.add(lid)
        cur_lines_by_key[(l.get("net") or "", l.get("layer"))].append(l)

    frozen_line_total = 0
    frozen_line_ok = 0
    for l in (baseline_snap.get("lines") or baseline_snap.get("tracks") or []):
        net = str(l.get("net") or "")
        if not net or net in mut_nets:
            continue
        frozen_line_total += 1
        lid = l.get("id")
        if lid and lid in cur_line_ids:
            frozen_line_ok += 1
            continue
        # 兼容同网同层同宽共线合并：验证原线段两端及中点均落在当前同层同网某线段上
        x1, y1, x2, y2 = float(l["x1"]), float(l["y1"]), float(l["x2"]), float(l["y2"])
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        cands = cur_lines_by_key.get((net, l.get("layer")), [])
        covered = any(
            _pt_seg_d(x1, y1, float(cl["x1"]), float(cl["y1"]), float(cl["x2"]), float(cl["y2"])) <= pos_tol_mil
            and _pt_seg_d(x2, y2, float(cl["x1"]), float(cl["y1"]), float(cl["x2"]), float(cl["y2"])) <= pos_tol_mil
            and _pt_seg_d(mx, my, float(cl["x1"]), float(cl["y1"]), float(cl["x2"]), float(cl["y2"])) <= pos_tol_mil
            for cl in cands
        )
        if covered:
            frozen_line_ok += 1
        else:
            is_hs = _is_high_speed_net(net)
            if allow_low_speed_adjust and not is_hs:
                warnings.append({
                    "code": "PCB.FROZEN.LOW_SPEED_ADJUSTED",
                    "net": net,
                    "layer": l.get("layer"),
                    "id": lid,
                    "detail": f"低速网络 {net} 层 {l.get('layer')} 老线 {lid} 已微调让路（高速线未受影响）",
                })
            else:
                issues.append({
                    "code": "PCB.FROZEN.HIGH_SPEED_MODIFIED" if (allow_low_speed_adjust and is_hs) else "PCB.FROZEN.LINE_MODIFIED",
                    "net": net,
                    "layer": l.get("layer"),
                    "id": lid,
                    "detail": f"{'高速' if is_hs else ''}冻结网络 {net} 层 {l.get('layer')} 既定走线 {lid} 缺失或被篡改",
                })

    # 3. 冻结网络过孔核验
    cur_vias_by_net = defaultdict(list)
    for v in (current_snap.get("vias") or []):
        cur_vias_by_net[str(v.get("net") or "")].append(v)
    frozen_via_total = 0
    frozen_via_ok = 0
    for v in (baseline_snap.get("vias") or []):
        net = str(v.get("net") or "")
        if not net or net in mut_nets:
            continue
        frozen_via_total += 1
        vx, vy = float(v["x"]), float(v["y"])
        matched = any(math.hypot(float(cv["x"]) - vx, float(cv["y"]) - vy) <= pos_tol_mil for cv in cur_vias_by_net.get(net, []))
        if matched:
            frozen_via_ok += 1
        else:
            is_hs = _is_high_speed_net(net)
            if allow_low_speed_adjust and not is_hs:
                warnings.append({
                    "code": "PCB.FROZEN.LOW_SPEED_ADJUSTED",
                    "net": net,
                    "id": v.get("id"),
                    "detail": f"低速网络 {net} 老过孔 {v.get('id')} ({round(vx/MIL_PER_MM,2)},{round(vy/MIL_PER_MM,2)})mm 已微调",
                })
            else:
                issues.append({
                    "code": "PCB.FROZEN.HIGH_SPEED_MODIFIED" if (allow_low_speed_adjust and is_hs) else "PCB.FROZEN.VIA_DELETED",
                    "net": net,
                    "id": v.get("id"),
                    "detail": f"{'高速' if is_hs else ''}冻结网络 {net} 既定过孔 {v.get('id')} ({round(vx/MIL_PER_MM,2)},{round(vy/MIL_PER_MM,2)})mm 缺失或移位",
                })

    overall = "BLOCK" if issues else ("PASS_WITH_WARN" if warnings else "PASS")
    return {
        "overall": overall,
        "frozen_comps": {"ok": frozen_comp_ok, "total": frozen_comp_total},
        "frozen_lines": {"ok": frozen_line_ok, "total": frozen_line_total},
        "frozen_vias": {"ok": frozen_via_ok, "total": frozen_via_total},
        "issue_count": len(issues),
        "warning_count": len(warnings),
        "issues": issues,
        "warnings": warnings,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="PCB 机械孔白名单对账与稳定性/效率全维度布线守卫（离线/内置 CLI 只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("snapshot", help="冻结受保护机械孔白名单快照")
    sp.add_argument("--input", help="离线 PCB 孔位 JSON（不传则经内置 CLI 读取当前 PCB）")
    sp.add_argument("--out", required=True, help="输出基线快照 JSON（默认拒绝覆盖）")
    sp.add_argument("--overwrite", action="store_true", help="允许覆盖已有快照文件")

    sb = sub.add_parser("snapshot-board", help="一次 CLI 调用拉取全板统一快照，供 verify-holes/check-placement/check-routing/check-diff-pairs/check-power-widths/check-silkscreen/pcb_teardrop/render-svg 离线复用")
    sb.add_argument("--out", required=True, help="输出全板快照 JSON（默认拒绝覆盖）")
    sb.add_argument("--overwrite", action="store_true", help="允许覆盖已有快照文件")

    rs = sub.add_parser("render-svg", help="纯标准库离线分层 SVG 预览渲染（从 board_snapshot.json 生成矢量图供视觉复核）")
    rs.add_argument("--input", required=True, help="snapshot-board 或布线 JSON")
    rs.add_argument("--out", required=True, help="输出 SVG 文件路径（默认拒绝覆盖）")
    rs.add_argument("--layers", help="逗号分隔只渲染的铜层 ID，如 '1,2'（默认全部铜层）")
    rs.add_argument("--overwrite", action="store_true", help="允许覆盖已有 SVG 文件")

    vp = sub.add_parser("verify-holes", help="核对当前机械孔与基线快照一致")
    vp.add_argument("--baseline", required=True, help="snapshot 生成的基线 JSON")
    vp.add_argument("--current", help="离线当前孔位 JSON（不传则经内置 CLI 读取当前 PCB）")
    vp.add_argument("--json-out", help="完整核对报告输出路径")
    vp.add_argument("--overwrite", action="store_true", help="允许覆盖已有报告文件")

    vf = sub.add_parser("verify-frozen", help="旧板增量改版冻结守卫：断言未变动网络的既有器件/走线/过孔 100%% 未被误改（PC-12）")
    vf.add_argument("--baseline", required=True, help="改版前 snapshot-board 生成的原板基线 JSON")
    vf.add_argument("--current", required=True, help="改版后 snapshot-board 生成的当前快照 JSON")
    vf.add_argument("--mutable-nets", help="允许变动的网络列表（逗号分隔字符串，或 JSON 数组文件路径）")
    vf.add_argument("--mutable-comps", help="允许增删/移位的器件位号列表（逗号分隔字符串，或 JSON 数组文件路径）")
    vf.add_argument("--allow-low-speed-adjust", action="store_true", help="高速冻结老线仍硬拦 BLOCK，普通低速老线局部微调降级为 WARN 并列明清册（PC-16）")
    vf.add_argument("--json-out", help="完整核对报告输出路径")
    vf.add_argument("--overwrite", action="store_true", help="允许覆盖已有报告文件")

    cp = sub.add_parser("check-routing", help="检查布线稳定性与效率：硬拦锐角/90°直角/任意角度斜线/悬空残线，告警超长45°跨区斜线/缺回流地孔/双层割地/过多过孔；支持 --only-nets / --baseline 增量复核与工程豁免")
    cp.add_argument("--input", help="离线走线或 board_snapshot JSON（不传则经内置 CLI 读取当前 PCB）")
    cp.add_argument("--only-nets", help="逗号分隔的本次改动网络列表（增量模式：仅展示所列网络，--json-out 仍写全板报告防基线污染）")
    cp.add_argument("--baseline", help="上次 check-routing 生成的 JSON（增量差分：仅展示相对基线新增项；零新增 BLOCK 退 0 并提示历史遗留）")
    cp.add_argument("--exempt-nets", help="逗号分隔的工程豁免网络（如 RF 天线/异形铜皮，豁免 NON_45_ANGLE 与 RIGHT_ANGLE；锐角与悬空残线永不豁免）")
    cp.add_argument("--allow-right-angle", action="store_true", help="低速/非高速板工程权衡：将 90° L 形直角由 BLOCK 降级为 WARN")
    cp.add_argument("--json-out", help="完整全板检查报告输出路径")
    cp.add_argument("--overwrite", action="store_true", help="允许覆盖已有报告文件")

    ovp = sub.add_parser("check-overlaps", help="零配置全板器件全包络防重叠与板框越界硬守卫（弥补原生 DRC 不检器件碰撞盲区，PC-08）")
    ovp.add_argument("--input", help="离线器件或 board_snapshot JSON（不传则经内置 CLI 读取当前 PCB）")
    ovp.add_argument("--json-out", help="完整检查报告输出路径")
    ovp.add_argument("--overwrite", action="store_true", help="允许覆盖已有报告文件")

    pp = sub.add_parser("check-placement", help="全板器件防重叠/板框硬守卫 + 可选块级 near/apart 距离约束校验")
    pp.add_argument("--rules", help="可选：块级距离规则 JSON（rules:[{id,type,ref_a,ref_b,max_mm|min_mm}]）；省略时仍执行零配置全板防重叠检查")
    pp.add_argument("--input", help="离线器件或 board_snapshot JSON（不传则经内置 CLI 读取当前 PCB）")
    pp.add_argument("--json-out", help="完整检查报告输出路径")
    pp.add_argument("--overwrite", action="store_true", help="允许覆盖已有报告文件")

    dp = sub.add_parser("check-diff-pairs", help="差分对连接距离与对称性审计：等长差、紧耦合间距、过孔对称性与线宽一致性")
    dp.add_argument("--pairs", help="逗号分隔差分对，如 '485A:485B,USB_DP:USB_DM'（省略时自动按命名规则识别）")
    dp.add_argument("--rules", help="差分对规则 JSON（pairs:[{name,net_p,net_n,max_skew_mm,max_gap_mm,max_via_diff}]）")
    dp.add_argument("--input", help="离线布线 JSON（不传则经内置 CLI 读取当前 PCB）")
    dp.add_argument("--json-out", help="完整检查报告输出路径")
    dp.add_argument("--overwrite", action="store_true", help="允许覆盖已有报告文件")

    pw = sub.add_parser("check-power-widths", help="布线后电源/大电流网络最小线宽语义审计")
    pw.add_argument("--rules", required=True, help="电源最小线宽声明 JSON（nets:[{net,min_width_mm}]）")
    pw.add_argument("--input", help="离线走线 JSON（不传则经内置 CLI 读取当前 PCB）")
    pw.add_argument("--json-out", help="完整检查报告输出路径")
    pw.add_argument("--overwrite", action="store_true", help="允许覆盖已有报告文件")

    sk = sub.add_parser("check-silkscreen", help="PCB 丝印位号朝向、线宽/字高、防压焊盘/互压与连接器引脚标注守卫")
    sk.add_argument("--input", help="离线全板快照 JSON（不传则经内置 CLI 读取当前 PCB）")
    sk.add_argument("--json-out", help="完整检查报告输出路径")
    sk.add_argument("--overwrite", action="store_true", help="允许覆盖已有报告文件")

    aa = sub.add_parser("audit-all", help="P4 一键七维综合守卫（复用 snapshot-board 或单次拉取，同时执行机械孔/防重叠/布局/布线/差分对/电源线宽/丝印全检）")
    aa.add_argument("--input", help="可选：snapshot-board 生成的全板统一快照 JSON（不传则经内置 CLI 单次拉取）")
    aa.add_argument("--baseline", help="可选：snapshot 生成的机械孔基线 JSON")
    aa.add_argument("--placement-rules", help="可选：G1 块级布局距离规则 JSON")
    aa.add_argument("--power-rules", help="可选：G1 电源最小线宽与过孔规则 JSON")
    aa.add_argument("--diff-rules", help="可选：差分对规则 JSON")
    aa.add_argument("--pairs", help="可选：逗号分隔差分对，如 '485A:485B'")
    aa.add_argument("--exempt-nets", help="可选：工程豁免网络列表")
    aa.add_argument("--allow-right-angle", action="store_true", help="低速板将 90° L 形直角降级为 WARN")
    aa.add_argument("--with-jlc-dfm", action="store_true", help="后续使用嘉立创 DFM 客户端复检时，跳过与 DFM 冲突的离线丝印几何检查")
    aa.add_argument("--json-out", help="完整综合审计报告输出路径")
    aa.add_argument("--overwrite", action="store_true", help="允许覆盖已有报告文件")

    a = ap.parse_args(argv)
    try:
        cfg = load_routing_rules()
        if a.cmd == "snapshot":
            raw = json.loads(Path(a.input).read_text(encoding="utf-8")) if a.input else _fetch_live(LIVE_SNAPSHOT_JS)
            snap = extract_protected_holes(raw, cfg)
            _write_json(a.out, snap, overwrite=a.overwrite)
            print(f"PASS  已冻结受保护机械孔 {snap['hole_count']} 个 → {a.out}")
            return 0
        if a.cmd == "snapshot-board":
            snap = _fetch_live(LIVE_BOARD_SNAPSHOT_JS)
            _write_json(a.out, snap, overwrite=a.overwrite)
            print(
                f"PASS  全板统一快照已保存 → {a.out}（器件 {len(snap.get('components') or [])} / 焊盘 {len(snap.get('pad_centers') or [])} / "
                f"铜线 {len(snap.get('tracks') or [])} / 过孔 {len(snap.get('via_centers') or [])} / 孔位 {len(snap.get('holes') or [])} / "
                f"丝印位号 {len(snap.get('silk_attrs') or [])} / 丝印文字 {len(snap.get('silk_strings') or [])}）"
            )
            return 0
        if a.cmd == "render-svg":
            raw = json.loads(Path(a.input).read_text(encoding="utf-8"))
            ly_list = [int(x.strip()) for x in a.layers.split(",") if x.strip()] if a.layers else None
            svg_txt = render_board_svg(raw, layers=ly_list)
            out_p = Path(a.out)
            if out_p.exists() and not a.overwrite:
                raise ValueError(f"输出文件已存在，拒绝覆盖：{out_p}（如需覆盖请显式传 --overwrite）")
            out_p.write_text(svg_txt, encoding="utf-8")
            print(f"PASS  离线分层 SVG 预览已生成 → {a.out}")
            return 0
        if a.cmd == "verify-frozen":
            def _load_list_arg(val):
                if not val:
                    return []
                p = Path(val)
                if p.exists() and p.is_file():
                    data = json.loads(p.read_text(encoding="utf-8-sig"))
                    return list(data) if isinstance(data, (list, set)) else list(data.keys())
                return [x.strip() for x in str(val).split(",") if x.strip()]
            base_b = json.loads(Path(a.baseline).read_text(encoding="utf-8-sig"))
            cur_b = json.loads(Path(a.current).read_text(encoding="utf-8-sig"))
            rep = verify_frozen_board(
                base_b,
                cur_b,
                mutable_nets=_load_list_arg(a.mutable_nets),
                mutable_comps=_load_list_arg(a.mutable_comps),
                allow_low_speed_adjust=bool(getattr(a, "allow_low_speed_adjust", False)),
            )
            if a.json_out:
                _write_json(a.json_out, rep, overwrite=a.overwrite)
            fc, fl, fv = rep["frozen_comps"], rep["frozen_lines"], rep["frozen_vias"]
            if rep["overall"] in ("PASS", "PASS_WITH_WARN"):
                wnote = f"，低速老线受控微调 {rep['warning_count']} 处" if rep.get("warning_count") else ""
                print(f"{rep['overall']}  冻结核心区完好未误改（冻结器件 {fc['ok']}/{fc['total']} / 冻结走线 {fl['ok']}/{fl['total']} / 冻结过孔 {fv['ok']}/{fv['total']}{wnote}）")
                for w in (rep.get("warnings") or [])[:15]:
                    print(f"  - [WARN][{w['code']}] {w['detail']}")
                return 0
            print(f"BLOCK 冻结区检出 {rep['issue_count']} 处违例（器件 {fc['ok']}/{fc['total']} / 走线 {fl['ok']}/{fl['total']} / 过孔 {fv['ok']}/{fv['total']}）")
            for it in rep["issues"][:25]:
                print(f"  - [{it['code']}] {it['detail']}")
            return 1
        if a.cmd == "verify-holes":
            base = json.loads(Path(a.baseline).read_text(encoding="utf-8"))
            cur = json.loads(Path(a.current).read_text(encoding="utf-8")) if a.current else _fetch_live(LIVE_SNAPSHOT_JS)
            rep = verify_holes(base, cur, cfg)
            if a.json_out:
                _write_json(a.json_out, rep, overwrite=a.overwrite)
            if rep["overall"] == "PASS":
                print(f"PASS  受保护机械孔 {rep['matched_count']}/{rep['baseline_count']} 全部完整一致")
                return 0
            print(f"BLOCK 机械孔校验失败：{rep['issue_count']} 处异常（匹配 {rep['matched_count']}/{rep['baseline_count']}）")
            for it in rep["issues"]:
                print(f"  - [{it['code']}] {it['detail']}")
            return 1
        if a.cmd == "check-overlaps":
            pcfg = load_placement_rules()
            comp_data = json.loads(Path(a.input).read_text(encoding="utf-8")) if a.input else _fetch_live(LIVE_COMPONENTS_JS)
            rep = check_component_overlaps(comp_data, pcfg)
            if a.json_out:
                _write_json(a.json_out, rep, overwrite=a.overwrite)
            if rep["overall"] in ("PASS", "PASS_WITH_WARN"):
                gap_s = f"，全局最小净距 {rep['min_clearance_mm']}mm" if rep["min_clearance_mm"] is not None else ""
                print(f"{rep['overall']}  全板 {rep['component_count']} 颗器件零重叠、零越界{gap_s}（WARN={rep['warning_count']}）")
                for w in rep["warnings"][:15]:
                    print(f"  - [WARN][{w['code']}] {w['detail']}")
                return 0
            print(
                f"BLOCK 检出器件全包络重叠 {rep['overlap_count']} 对"
                f"（致命焊盘直接叠压 {rep['pad_overlap_count']} 对 / 本体丝印包络重叠 {rep.get('body_envelope_overlap_count', rep['overlap_count'] - rep['pad_overlap_count'])} 对）、"
                f"板边出框 {rep['out_of_board_count']} 颗"
            )
            for v in rep["violations"][:25]:
                print(f"  - [{v['code']}] {v['detail']}")
            for w in rep["warnings"][:10]:
                print(f"  - [WARN][{w['code']}] {w['detail']}")
            return 1
        if a.cmd == "check-placement":
            pcfg = load_placement_rules()
            comp_data = json.loads(Path(a.input).read_text(encoding="utf-8")) if a.input else _fetch_live(LIVE_COMPONENTS_JS)
            has_bbox = any(isinstance(c, dict) and (c.get("bbox") is not None or c.get("pad_bbox") is not None) for c in (comp_data.get("components") or []))
            ov_rep = check_component_overlaps(comp_data, pcfg) if (has_bbox or not a.rules) else None
            rule_rep = None
            if a.rules:
                rules_data = json.loads(Path(a.rules).read_text(encoding="utf-8"))
                rule_rep = check_placement_constraints(comp_data, rules_data)
            combined_violations = []
            combined_warnings = []
            if ov_rep:
                combined_violations.extend(ov_rep["violations"])
                combined_warnings.extend(ov_rep["warnings"])
            if rule_rep:
                combined_violations.extend(rule_rep["violations"])
            overall = "BLOCK" if combined_violations else ("PASS_WITH_WARN" if combined_warnings else "PASS")
            out_rep = {
                "overall": overall,
                "overlap_check": ov_rep,
                "rule_check": rule_rep,
                "rule_count": rule_rep["rule_count"] if rule_rep else 0,
                "violation_count": len(combined_violations),
                "warning_count": len(combined_warnings),
                "violations": combined_violations,
                "warnings": combined_warnings,
            }
            if a.json_out:
                _write_json(a.json_out, out_rep, overwrite=a.overwrite)
            if overall in ("PASS", "PASS_WITH_WARN"):
                r_msg = f"全部 {rule_rep['rule_count']} 条布局距离约束通过" if rule_rep else "零配置全板防重叠检查通过"
                ov_msg = f"；全板 {ov_rep['component_count']} 颗器件零重叠" if (ov_rep and rule_rep) else ""
                print(f"{overall}  {r_msg}{ov_msg}（WARN={len(combined_warnings)}）")
                for w in combined_warnings[:15]:
                    print(f"  - [WARN][{w['code']}] {w['detail']}")
                return 0
            print(f"BLOCK 布局守卫检出 {len(combined_violations)} 项阻断违例")
            for v in combined_violations[:25]:
                rid_s = f" {v['id']}：" if v.get("id") else " "
                print(f"  - [{v['code']}]{rid_s}{v['detail']}")
            return 1
        if a.cmd == "audit-all":
            pcfg = load_placement_rules()
            scfg = load_silkscreen_rules()
            board_data = json.loads(Path(a.input).read_text(encoding="utf-8")) if a.input else _fetch_live(LIVE_BOARD_SNAPSHOT_JS)
            base = json.loads(Path(a.baseline).read_text(encoding="utf-8")) if a.baseline else None
            pl_rules = json.loads(Path(a.placement_rules).read_text(encoding="utf-8")) if a.placement_rules else None
            pw_rules = json.loads(Path(a.power_rules).read_text(encoding="utf-8")) if a.power_rules else None
            dp_rules = json.loads(Path(a.diff_rules).read_text(encoding="utf-8")) if a.diff_rules else None
            pairs_arg = None
            if a.pairs:
                pairs_arg = []
                for item in str(a.pairs).split(","):
                    if ":" not in item:
                        raise ValueError(f"--pairs 格式应为 NET_P:NET_N，收到：{item}")
                    np_name, nn_name = (s.strip() for s in item.split(":", 1))
                    pairs_arg.append({"name": f"{np_name}/{nn_name}", "net_p": np_name, "net_n": nn_name})
            exempt_nets = {n.strip() for n in str(a.exempt_nets).split(",") if n.strip()} if a.exempt_nets else None
            rep = audit_pcb_all(
                board_data,
                baseline=base,
                placement_rules=pl_rules,
                power_rules=pw_rules,
                diff_rules=dp_rules,
                explicit_pairs=pairs_arg,
                exempt_nets=exempt_nets,
                allow_right_angle=bool(a.allow_right_angle),
                with_jlc_dfm=bool(a.with_jlc_dfm),
                routing_cfg=cfg,
                placement_cfg=pcfg,
                silk_cfg=scfg,
            )
            if a.json_out:
                _write_json(a.json_out, rep, overwrite=a.overwrite)
            print(f"{rep['overall']}  PCB 一键七维综合守卫｜BLOCK={rep['block_count']} / WARN={rep['warning_count']}")
            for gname, ginfo in rep["gates"].items():
                print(f"  - [{ginfo['status']:14s}] {gname:18s}｜{ginfo['summary']}（BLOCK={ginfo['blocks']}, WARN={ginfo['warnings']}）")
            return 0 if rep["overall"] in ("PASS", "PASS_WITH_WARN") else 1
        if a.cmd == "check-diff-pairs":
            raw = json.loads(Path(a.input).read_text(encoding="utf-8")) if a.input else _fetch_live(LIVE_ROUTING_JS)
            rules_data = json.loads(Path(a.rules).read_text(encoding="utf-8")) if a.rules else None
            pairs_arg = None
            if a.pairs:
                pairs_arg = []
                for item in str(a.pairs).split(","):
                    if ":" not in item:
                        raise ValueError(f"--pairs 格式应为 NET_P:NET_N，收到：{item}")
                    np_name, nn_name = (s.strip() for s in item.split(":", 1))
                    pairs_arg.append({"name": f"{np_name}/{nn_name}", "net_p": np_name, "net_n": nn_name})
            rep = check_diff_pairs(raw, cfg, rules_data=rules_data, explicit_pairs=pairs_arg)
            if a.json_out:
                _write_json(a.json_out, rep, overwrite=a.overwrite)
            if rep["pair_count"] == 0:
                print("PASS  未检出差分对网络（如需指定无标准后缀的差分对请传 --pairs 或 --rules）")
                return 0
            if rep["overall"] in ("PASS", "PASS_WITH_WARN"):
                print(f"{rep['overall']}  已审计 {rep['pair_count']} 对差分对（BLOCK=0, WARN={rep['warning_count']}）")
                for r in rep["results"]:
                    print(
                        f"  - {r['name']} ({r['net_p']}/{r['net_n']})：长 {r['len_p_mm']}/{r['len_n_mm']}mm"
                        f"（差 {r['skew_mm']}mm ≤ {r['max_skew_mm']}mm）｜耦合 P90={r['gap_p90_mm']}mm / max={r['gap_max_mm']}mm"
                        f"｜过孔 {r['vias_p']}/{r['vias_n']}｜线宽 {r['width_p_mm']}/{r['width_n_mm']}mm"
                    )
                for w in rep["warnings"][:15]:
                    print(f"  - [WARN][{w['code']}] {w['detail']}")
                return 0
            print(f"BLOCK 差分对审计检出 {rep['violation_count']} 项违例（共 {rep['pair_count']} 对，另含 {rep['warning_count']} WARN）")
            for r in rep["results"]:
                print(
                    f"  - {r['name']} ({r['net_p']}/{r['net_n']})：长 {r['len_p_mm']}/{r['len_n_mm']}mm"
                    f"（差 {r['skew_mm']}mm / 限 {r['max_skew_mm']}mm）｜耦合 P90={r['gap_p90_mm']}mm / max={r['gap_max_mm']}mm"
                    f"｜过孔 {r['vias_p']}/{r['vias_n']}｜线宽 {r['width_p_mm']}/{r['width_n_mm']}mm"
                )
            for v in rep["violations"][:20]:
                print(f"  - [{v['code']}] {v['detail']}")
            for w in rep["warnings"][:10]:
                print(f"  - [WARN][{w['code']}] {w['detail']}")
            return 1
        if a.cmd == "check-power-widths":
            rules_data = json.loads(Path(a.rules).read_text(encoding="utf-8"))
            raw = json.loads(Path(a.input).read_text(encoding="utf-8")) if a.input else _fetch_live(LIVE_ROUTING_JS)
            rep = check_power_widths(raw, rules_data, cfg)
            if a.json_out:
                _write_json(a.json_out, rep, overwrite=a.overwrite)
            if rep["overall"] in ("PASS", "PASS_WITH_WARN"):
                print(f"{rep['overall']}  全部 {rep['net_count']} 个电源/大电流网络满足最小线宽要求（WARN={rep.get('warning_count', 0)}）")
                for w in rep.get("warnings", [])[:15]:
                    print(f"  - [WARN][{w['code']}] {w['detail']}")
                return 0
            print(f"BLOCK 电源线宽审计检出 {rep['violation_count']} 处异常")
            for v in rep["violations"][:20]:
                print(f"  - [{v['code']}] {v['detail']}")
            return 1
        if a.cmd == "check-silkscreen":
            silk_cfg = load_silkscreen_rules()
            raw = json.loads(Path(a.input).read_text(encoding="utf-8")) if a.input else _fetch_live(LIVE_BOARD_SNAPSHOT_JS)
            rep = check_silkscreen(raw, silk_cfg)
            if a.json_out:
                _write_json(a.json_out, rep, overwrite=a.overwrite)
            cnt = rep["counts"]
            if rep["overall"] == "PASS":
                print(f"PASS  PCB 丝印体检通过（位号 {cnt['silk_attrs']} / 丝印文字 {cnt['silk_strings']} / 连接器 {cnt['connectors']}，WARN=0）")
                return 0
            print(f"PASS_WITH_WARN  PCB 丝印检出 {rep['warning_count']} 项告警（位号 {cnt['silk_attrs']} / 丝印文字 {cnt['silk_strings']} / 连接器 {cnt['connectors']}）")
            for w in rep["warnings"][:20]:
                print(f"  - [WARN][{w['code']}] {w['detail']}")
            return 0
        raw = json.loads(Path(a.input).read_text(encoding="utf-8")) if a.input else _fetch_live(LIVE_BOARD_SNAPSHOT_JS)
        exempt_nets = {n.strip() for n in str(a.exempt_nets).split(",") if n.strip()} if getattr(a, "exempt_nets", None) else None
        full_rep = check_routing_angles(raw, cfg, exempt_nets=exempt_nets, allow_right_angle=bool(getattr(a, "allow_right_angle", False)))
        rep = full_rep
        only_nets = None
        if getattr(a, "only_nets", None):
            only_nets = {n.strip() for n in str(a.only_nets).split(",") if n.strip()}
            if not only_nets:
                raise ValueError("--only-nets 不能为空")
            rep = filter_routing_report_by_nets(full_rep, only_nets)
        delta_info = None
        if getattr(a, "baseline", None):
            base_rep = json.loads(Path(a.baseline).read_text(encoding="utf-8"))
            delta_info = diff_routing_reports(base_rep, rep)
            rep["delta"] = delta_info
        if a.json_out:
            # --json-out 始终保存完整全板报告，防止连续使用 --only-nets 污染下次 --baseline
            out_payload = dict(full_rep)
            if only_nets:
                out_payload["scope_only_nets"] = sorted(only_nets)
            if delta_info is not None:
                out_payload["delta"] = delta_info
            _write_json(a.json_out, out_payload, overwrite=a.overwrite)

        def _fmt_issue(it, prefix=""):
            code = it["code"]
            net_s = it["net"] or "(无名)"
            if code == "PCB.ROUTE.NON_45_ANGLE":
                return (
                    f"  - {prefix}[{code}] 网络 {net_s}｜层 {it['layer']}｜图元 {it.get('track_id', '')}"
                    f"｜方向角 {it['angle_deg']}°（偏离 0°/45°/90° {it['deviation_deg']}°）｜长 {it['length_mm']}mm"
                )
            if code == "PCB.ROUTE.LONG_DIAGONAL":
                ids = ",".join(it.get("track_ids") or [])
                return (
                    f"  - {prefix}[{code}] 网络 {net_s}｜层 {it['layer']}"
                    f"｜45° 连续斜线长 {it['length_mm']}mm > 跨区上限 {it['max_45_chamfer_len_mm']}mm（图元 {ids}）"
                )
            if code == "PCB.ROUTE.DANGLING_STUB":
                return (
                    f"  - {prefix}[{code}] 网络 {net_s}｜层 {it['layer']}｜图元 {it.get('track_id', '')}"
                    f"｜悬空端点 ({it['x']},{it['y']})｜长 {it['length_mm']}mm（开路反射/天线隐患）"
                )
            if code == "PCB.ROUTE.VIA_NO_RETURN_GND":
                return (
                    f"  - {prefix}[{code}] 网络 {net_s}｜过孔 ({it['x']},{it['y']})"
                    f"｜距最近 GND 回流孔 {it['nearest_gnd_mm']}mm > {it['max_signal_via_to_gnd_mm']}mm（建议就近补回流地过孔）"
                )
            if code == "PCB.ROUTE.REF_PLANE_CUT":
                ids = ",".join(it.get("track_ids") or [])
                return (
                    f"  - {prefix}[{code}] 网络 {net_s}｜底层(层 {it['layer']}) 连续走线 {it['length_mm']}mm > {it['bottom_ref_layer_max_trace_mm']}mm"
                    f"（疑似割裂双层板底层 GND 参考地平面；图元 {ids}）"
                )
            if code == "PCB.ROUTE.EXCESSIVE_VIAS":
                return (
                    f"  - {prefix}[{code}] 网络 {net_s}｜信号网换层过孔 {it['via_count']} 颗 > {it['max_signal_net_vias']} 颗"
                    f"（建议优化走线拓扑减少反复换层）"
                )
            if code == "PCB.ROUTE.CONCENTRIC_VIA":
                return (
                    f"  - {prefix}[{code}] 网络 {net_s}｜({it['x']},{it['y']}) 存在重叠/同心过孔（间距 {it['dist_mm']}mm，钻径 {it.get('hole_dia_pair_mm')}，请核钻孔输出防叠孔破损）"
                )
            if code == "PCB.ROUTE.VIA_IN_SMD_PAD":
                return (
                    f"  - {prefix}[{code}] 网络 {net_s}｜层 {it['layer']}｜({it['x']},{it['y']}) 普通过孔落入贴片焊盘 {it.get('pad_size_mm')}mm 开窗"
                    f"（防回流焊吸锡虚焊；阻焊盖油≠盘中孔树脂塞孔盖帽）"
                )
            if code == "PCB.ROUTE.PAD_GRAZING":
                return (
                    f"  - {prefix}[{code}] 网络 {net_s}｜层 {it['layer']}｜图元 {it.get('track_id', '')}"
                    f"｜焊盘 ({it['x']},{it['y']}) 擦边接入：走线中心线在焊盘外沿外 {it['centerline_outside_mil']}mil"
                    f"（线宽 {it['trace_width_mil']}mil，无主线进盘，存在阻焊偏位/虚连隐患，请拉入焊盘中心）"
                )
            if code in ("PCB.ROUTE.BODY_KEEPOUT", "PCB.ROUTE.BODY_REVIEW", "PCB.ROUTE.PAD_SIDE_EXIT"):
                return f"  - {prefix}[{code}] 网络 {net_s}｜层 {it['layer']}｜图元 {it['track_id']}｜{it['detail']}"
            if code == "PCB.ROUTE.PAD_CORNER_EXIT":
                sugg = f"（建议沿轴向先居中直出 ≥{it['suggested_axial_exit_mm']}mm 后再转 45°）" if it.get("suggested_axial_exit_mm") else ""
                if it.get("kind") == "diagonal_from_pad":
                    return (
                        f"  - {prefix}[{code}] 网络 {net_s}｜层 {it['layer']}｜图元 {it.get('track_id', '')}"
                        f"｜焊盘 ({it['x']},{it['y']}) 尺寸 {it.get('pad_size_mm')}mm 走线呈 {it['angle_deg']}° 从拐角斜出{sugg}"
                    )
                return (
                    f"  - {prefix}[{code}] 网络 {net_s}｜层 {it['layer']}｜图元 {it.get('track_id', '')}"
                    f"｜焊盘 ({it['x']},{it['y']}) 出线偏离焊盘边中点 {it.get('offset_mm')}mm{sugg}"
                )
            if code == "PCB.ROUTE.TEARDROP_RECOMMENDED":
                return (
                    f"  - {prefix}[{code}] 检出 {it['candidate_count']} 处细走线(最细 {it['min_trace_width_mm']}mm ≤ {it['max_fine_trace_mm']}mm)接入焊盘未覆泪滴"
                    f"（示例网络：{net_s}）｜布线定稿后可运行 `pcb_teardrop.py add --manifest teardrops.json` 自动为布线-焊盘连接处加泪滴并重建铺铜（过孔默认不加，PC-06），随后复跑 drc_check.py"
                )
            hint = f" [焊盘微折线→{it['pad_target']}]" if it.get("hint") == "pad_micro_stub" else ""
            return f"  - {prefix}[{code}] 网络 {net_s}｜层 {it['layer']}｜({it['x']},{it['y']})｜夹角 {it['angle_deg']}°{hint}"

        scope_tag = f"｜仅改动网 {','.join(sorted(only_nets))}" if only_nets else ""
        if delta_info is not None:
            nb = delta_info["new_violations"]
            nw = delta_info["new_warnings"]
            print(
                f"增量布线复核{scope_tag}｜新增 BLOCK {len(nb)} / 新增 WARN {len(nw)}｜"
                f"已消除 {delta_info['resolved_violation_count']} BLOCK + {delta_info['resolved_warning_count']} WARN｜"
                f"跳过未变历史项 {delta_info['unchanged_violation_count']} BLOCK + {delta_info['unchanged_warning_count']} WARN"
            )
            for v in nb[:20]:
                print(_fmt_issue(v, "[新增]"))
            for w in nw[:15]:
                print(_fmt_issue(w, "[新增WARN]"))
            hist_blocks = max(0, len(full_rep["violations"]) - len(nb))
            if not nb:
                hist_note = f"（HISTORICAL_BLOCK={hist_blocks}，最终 G4/G5 放行前须跑全量 check-routing 清零）" if hist_blocks else "（历史未变项已自动跳过）"
                print(f"PASS  本次改动零新增阻断级布线违例{hist_note}")
                return 0
            return 1

        if rep["overall"] in ("PASS", "PASS_WITH_WARN"):
            print(
                f"{rep['overall']}{scope_tag}  已扫描 {rep['segment_count']} 条线段，零锐角、零 90° 直角、零任意角度斜线与悬空残线阻断"
                + (f"（含 {len(rep.get('warnings', []))} 条 WARN）" if rep.get("warnings") else "")
            )
            for w in rep.get("warnings", [])[:15]:
                print(_fmt_issue(w, "[WARN]"))
            if rep.get("epad_via_info_count"):
                print(
                    f"  注：检出 {rep['epad_via_info_count']} 处 QFN/DFN 紧凑中心散热焊盘(EPAD)内接地/热过孔（已按拓扑识别豁免普通盘中孔告警；"
                    "量产贴片请确认盘中孔盖油/塞孔工艺与钢网开窗率 60%–70%）"
                )
            return 0
        stub_note = (
            f"；其中 {rep['pad_micro_stub_count']} 处为焊盘微折线（≤{cfg.get('pad_micro_stub_max_len_mil')}mil，可直接删微折线并收拢至焊盘中心）"
            if rep.get("pad_micro_stub_count")
            else ""
        )
        print(
            f"BLOCK{scope_tag} 检出 {rep['acute_angle_count']} 处锐角、{rep['right_angle_count']} 处 90° 直角、"
            f"{rep['non_45_angle_count']} 处任意角度斜线、{rep['dangling_stub_count']} 处悬空残线"
            f"（扫描 {rep['segment_count']} 条线段{stub_note}；另含 {len(rep.get('warnings', []))} 条 WARN）"
        )
        for v in rep["violations"][:20]:
            print(_fmt_issue(v))
        for w in rep.get("warnings", [])[:10]:
            print(_fmt_issue(w, "[WARN]"))
        return 1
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
