#!/usr/bin/env python3
"""Gerber 导出包独立复核：直接读文件，不依赖 EDA 的 DRC 自述。

做三件事：
  1) 文件结构：必需/应有层文件齐全(清单见 data/jlc-gerber-layout.json)，内层数与层数一致
  2) 格式与内容：单位/格式一致、以 M02/M30 收尾、板框闭合、铜层非空
  3) 从文件反推实测值(最小线宽/最小孔径/槽宽/板尺寸/阻焊桥/铜到板边/孔环/丝印到焊盘)，
     交给 spec_check 与嘉立创规范库对照

解析层已抽到 gerber_parse.py（纯解析 + 几何原语）；本文件只做检查编排、判定与输出。
报告会明确列出"未覆盖"项（UNCOVERED），不会被当成通过。

退出码：0 声明范围内无阻断；1 存在阻断；2 BLOCKED(无法解析/缺工艺声明/严格模式缺证据)。
退出 0 不代表板子能生产，也不代表电路正确。
"""
import argparse
import bisect
import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spec_check as sc  # noqa: E402
from gerber_parse import (  # noqa: E402,F401  解析层；保留这些名字以便 gg.xxx 旧调用方仍可用
    LAYOUT, MM_PER_INCH, Unsupported, _PAD_MATCH_MM, _arc_points, _bbox_gap, _calib_scale,
    _flash_bbox, _flash_gap, _pt_bbox, _pt_seg, _seg_bbox, _seg_flash_gap, _seg_seg,
    classify, decode, outline_closed, parse_drill, parse_gerber, read_package,
)

ROOT = Path(__file__).resolve().parents[1]


class _Ctx:
    """一次复核的共享上下文。检查函数只读写这里，不互相传参，顺序由 check_package 固定。"""

    def __init__(self, files, process):
        self.files = files
        self.process = process
        self.items = []
        self.meas = {}
        self.notes = []
        self.names = set(files)
        self.inner = sorted(n for n in self.names if classify(n) == "inner")
        self.outer = sorted(n for n in self.names if classify(n) == "copper")
        # 单层板允许仅含单面铜层（GTL 或 GBL）；双层及以上按双外层(2) + 内层数推断
        declared_layers = self.process.get("layers") if isinstance(self.process, dict) else None
        if declared_layers == 1 and not self.inner and len(self.outer) == 1:
            self.inferred_layers = 1
        else:
            self.inferred_layers = 2 + len(self.inner)
        self.parsed = {}
        self.fmts = set()
        self.units = set()
        self.copper_ops = {}
        self.has_via_file = False

    def add(self, i, status, msg):
        self.items.append({"id": i, "status": status, "msg": msg})


def _check_layers(ctx):
    """声明层数 vs 包内推断层数。"""
    add, layers = ctx.add, (ctx.process.get("layers") if ctx.process else None)
    if layers is not None and layers != ctx.inferred_layers:
        add("GB.LAYERS.MATCH", "BLOCK",
            f"声明 {layers} 层，但包内推断 {ctx.inferred_layers} 层（外层铜 {ctx.outer or '无'}；内层文件 {len(ctx.inner)} 个 {ctx.inner or '无'}）")


def _check_files(ctx):
    """必需/应有文件清单、0 字节空文件。"""
    names, files, add = ctx.names, ctx.files, ctx.add
    declared_layers = ctx.process.get("layers") if isinstance(ctx.process, dict) else None
    is_single = declared_layers == 1
    # 1) 文件结构
    if is_single:
        if not ctx.outer:
            add("GB.FILE.REQUIRED", "BLOCK", "单层板缺少铜层文件（Gerber_TopLayer.GTL 或 Gerber_BottomLayer.GBL）")
        if "Gerber_TopSolderMaskLayer.GTS" not in names and "Gerber_BottomSolderMaskLayer.GBS" not in names:
            add("GB.FILE.REQUIRED", "BLOCK", "单层板缺少阻焊层文件（GTS 或 GBS）")
    for req in LAYOUT["required"]:
        if is_single and req["role"] in ("copper_top", "copper_bottom", "mask_top", "mask_bottom"):
            continue
        if req["name"] not in names:
            add("GB.FILE.REQUIRED", "BLOCK", f"缺少必需文件 {req['name']}（{req['role']}）" + (f"：{req['why']}" if req.get("why") else ""))
    for exp in LAYOUT["expected"]:
        if exp["name"] not in names:
            add("GB.FILE.EXPECTED", "WARN", f"缺少通常应有的文件 {exp['name']}（{exp['role']}）" + (f"：{exp['why']}" if exp.get("why") else ""))
    for n, b in files.items():
        if len(b) == 0:
            add("GB.FILE.EMPTY", "BLOCK", f"{n} 是 0 字节空文件")


def _parse_all(ctx):
    """解析各层与钻孔；格式/单位一致性；铜层近空告警。"""
    files, add = ctx.files, ctx.add
    parsed, fmts, units, copper_ops = ctx.parsed, ctx.fmts, ctx.units, ctx.copper_ops
    # 2) 解析各文件
    for n, b in sorted(files.items()):
        kind = classify(n)
        if kind in ("copper", "inner", "silk", "mask", "paste", "outline", "document"):
            try:
                g = parse_gerber(decode(b))
            except Unsupported as e:
                add("GB.PARSE", "BLOCK", f"{n} 无法解析：{e}（BLOCKED，不得视为通过）")
                continue
            parsed[n] = (kind, g)
            fmts.add(g["fmt"])
            units.add(g["unit"])
            if not g["ends_m02"]:
                add("GB.END.M02", "BLOCK", f"{n} 未以 M02* 结束（文件可能被截断）")
            if kind in ("copper", "inner"):
                copper_ops[n] = g["draws"] + g["flashes"] + g["regions"]
        elif kind == "drill":
            try:
                d = parse_drill(decode(b))
            except Unsupported as e:
                add("GB.PARSE", "BLOCK", f"{n} 无法解析：{e}")
                continue
            parsed[n] = ("drill", d)
            units.add(d["unit"])
            if not d["ends_m30"]:
                add("GB.END.M30", "BLOCK", f"{n} 未以 M30 结束（钻孔文件可能被截断）")
    if len(fmts) > 1:
        add("GB.FMT.CONSIST", "BLOCK", f"各层坐标格式不一致 {sorted(fmts)}")
    if len(units) > 1:
        add("GB.UNIT.CONSIST", "BLOCK", f"各文件单位不一致 {sorted(units)}")

    # 铜层是否近乎为空（启发式）
    h = LAYOUT["heuristics"]
    for n, ops in copper_ops.items():
        if ops < h["copper_layer_min_ops"]:
            add("GB.COPPER.EMPTY", "WARN", f"{n} 仅有 {ops} 个图形操作，几乎为空：{h['copper_layer_min_ops_why']}")

    # 未识别的 aperture 宏：不能静默变成 0 尺寸点（会让阻焊桥/丝印漏报，比误报更危险）
    for n, (kind, g) in parsed.items():
        uf = g.get("unknown_flash", 0)
        if uf:
            shapes = sorted(g.get("unknown_shapes") or {})
            add("GB.APERTURE.UNKNOWN", "WARN",
                f"{n} 有 {uf} 个开窗使用未识别的 aperture 宏 {shapes}：这些开窗未计入阻焊桥/丝印等几何检查，结果可能不完整")


def _check_outline(ctx):
    """板框闭合与外接尺寸（尺寸取 segments 端点，含圆弧离散点）。"""
    parsed, meas, add = ctx.parsed, ctx.meas, ctx.add
    # 3) 板框
    for n, (kind, g) in parsed.items():
        if kind != "outline":
            continue
        closed, odd = outline_closed(g["segments"])
        if not g["segments"]:
            add("GB.OUTLINE.EMPTY", "BLOCK", f"{n} 没有任何板框线段")
        elif not closed:
            add("GB.OUTLINE.CLOSED", "BLOCK", f"板框未闭合：{len(odd)} 个端点度数为奇数（例 {odd[:3]}）")
        else:
            # 板框尺寸必须用线段端点（含圆弧离散后的点），不能用 points——
            # points 只记每个 D01 的终点，异形板的弧顶会漏掉，导致板宽被低估。
            pts = [p for seg in g["segments"] for p in seg]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            w, hh = max(xs) - min(xs), max(ys) - min(ys)
            meas["board_w"], meas["board_h"] = round(w, 4), round(hh, 4)
            meas["min_board_dim"] = round(min(w, hh), 4)
            tag = "（含圆弧，已按 10° 离散，外接尺寸为近似）" if g["arcs"] else ""
            add("GB.OUTLINE.CLOSED", "PASS", f"板框闭合，外接尺寸 {w:.3f} × {hh:.3f} mm{tag}")


def _is_neg_copper(name, g):
    """负片内电层（*.GP<n> 或含 %IPNEG*%/LPC）图形代表挖铜/隔离，不能当正片铜统计线宽/板边/孔环。"""
    return bool(re.search(r"\.GP\d+$", name, re.I) or g.get("is_negative"))


def _derive_measures(ctx):
    """线宽 / 丝印线宽 / 孔径 / 槽宽 / Via 子集。"""
    parsed, meas, notes, add, names = ctx.parsed, ctx.meas, ctx.notes, ctx.add, ctx.names
    copper_ops = ctx.copper_ops
    neg_layers = [n for n, (k, g) in parsed.items() if k in ("copper", "inner") and _is_neg_copper(n, g)]
    if neg_layers:
        notes.append(f"检测到负片内电层 {neg_layers}：负片图形代表隔离/挖铜，不参与正片线宽/板边/孔环反推，请以 EDA DRC 与工厂 CAM 为准")
    # 4) 实测值反推（排除负片内电层）
    cu_w = [d for n, (k, g) in parsed.items() if k in ("copper", "inner") and not _is_neg_copper(n, g) for d in g["draw_dia"]]
    if cu_w:
        meas["min_track_width"] = round(min(cu_w), 4)
    elif copper_ops and any(copper_ops.values()):
        add("GB.TRACK.NONE", "WARN", "所有铜层都没有走线(只有焊盘/铺铜区域)：板子可能尚未布线或导出遗漏；未反推线宽，不得视为线宽合格")
    # 官方规范原文是“字符粗细”，只用 Text 段的画线宽度；非文字图形(元件轮廓等)单独给提示，避免误报
    silk_text = [d for n, (k, g) in parsed.items() if k == "silk" for d in g["by_section"].get("Text", [])]
    silk_gfx = [d for n, (k, g) in parsed.items() if k == "silk" for s, v in g["by_section"].items() if s != "Text" for d in v]
    if silk_text:
        meas["min_silk_width"] = round(min(silk_text), 4)
    elif any(k == "silk" for k, _ in parsed.values()):
        notes.append("丝印层没有文字画线段，未反推字符线宽")
    if silk_gfx and (not silk_text or min(silk_gfx) < min(silk_text)):
        notes.append(f"丝印非文字图形(元件轮廓/标记等)最细线宽 {min(silk_gfx):.4f}mm：不属于官方“字符粗细”规范，仅提示可能印不清晰")
    # 4.1.93 起额外导出 *_Via.DRL：它是 PTH_Through.DRL(全部金属化孔) 的过孔子集，不是“另一半”。
    # 插件孔 = PTH_Through 按孔径的个数 - Via 按孔径的个数（GB-01，已用实测包验证：过孔 51 个 == EDA API 过孔数）。
    via_hist, pth_hist = None, None
    for n, (k, d) in parsed.items():
        if k == "drill" and d["type"] == "plated":
            if n.upper().endswith("_VIA.DRL"):
                via_hist = d["hole_hist"]
            else:
                pth_hist = d["hole_hist"] if pth_hist is None else {**pth_hist, **d["hole_hist"]}
    ctx.has_via_file = via_hist is not None
    if ctx.has_via_file and pth_hist is not None:
        meas["via_count"] = sum(via_hist.values())
        th = {dia: c - via_hist.get(dia, 0) for dia, c in pth_hist.items() if c - via_hist.get(dia, 0) > 0}
        if th:
            meas["min_th_drill"] = min(th)
        bad = [dia for dia, c in via_hist.items() if c > pth_hist.get(dia, 0)]
        if bad:
            add("GB.DRILL.VIA_SUBSET", "BLOCK", f"_Via.DRL 中的孔径 {bad} 个数超过 PTH_Through.DRL，两文件不一致")
    for n, (k, d) in parsed.items():
        if k != "drill":
            continue
        if d["type"] == "plated" and d["hole_dias"]:
            meas["min_plated_drill"] = round(min(meas.get("min_plated_drill", 1e9), min(d["hole_dias"])), 4)
        if d["type"] == "nonplated" and d["hole_dias"]:
            meas["min_npth_drill"] = round(min(meas.get("min_npth_drill", 1e9), min(d["hole_dias"])), 4)
        if d["slot_dias"]:
            key = "min_slot_plated_width" if d["type"] == "plated" else "min_slot_npth_width"
            meas[key] = round(min(meas.get(key, 1e9), min(d["slot_dias"])), 4)
    if not any(classify(n) == "drill" for n in names):
        notes.append("包内无钻孔文件，未反推孔径（若板上有孔应已在 GB.FILE.EXPECTED 告警）")
    else:
        # 区分「包内确实没有这类孔/槽」与「有但算不出」，否则用户看到 NEEDS_EVIDENCE 无从判断
        # 注意解包层次：ctx.parsed 是 {文件名: (kind, data)}，必须三层解包
        drill_types = {d["type"] for _n, (_k, d) in parsed.items() if _k == "drill"}
        if "plated" in drill_types and "nonplated" not in drill_types:
            notes.append("包内只有金属化孔文件、没有 NPTH（无铜孔）文件：未反推 min_npth_drill / min_npth_ring")
        if not any(d["slot_count"] for _n, (_k, d) in parsed.items() if _k == "drill"):
            notes.append("包内钻孔文件没有任何槽（slot）：未反推 min_slot_plated_width / min_slot_npth_width")
        if not ctx.has_via_file:
            notes.append("该包没有 *_Via.DRL（旧版导出）：过孔与插件孔合并，未反推 min_th_drill")


def _check_copper_edge(ctx):
    """铜到板边：正片走线外缘（扣半线宽）、铺铜轮廓与焊盘边缘到板框线段的几何最短距离。"""
    parsed, meas = ctx.parsed, ctx.meas
    # 4.2) 铜到板边（锣边）：正片铜层走线外缘/铺铜轮廓/焊盘外缘 与 板框线段 的最短距离，纯 Gerber 几何
    outline_segs = [s for (_k, g) in parsed.values() if _k == "outline" for s in g["segments"]]
    cu_segs = [
        (s, (g["seg_w"][i] / 2) if (i < len(g["seg_w"]) and g["seg_w"][i]) else 0.0)
        for n, (_k, g) in parsed.items()
        if _k in ("copper", "inner") and not _is_neg_copper(n, g)
        for i, s in enumerate(g["segments"])
    ]
    cu_regions = [
        s for n, (_k, g) in parsed.items()
        if _k in ("copper", "inner") and not _is_neg_copper(n, g)
        for s in g.get("region_segments", [])
    ]
    cu_flashes = [
        f for n, (_k, g) in parsed.items()
        if _k in ("copper", "inner") and not _is_neg_copper(n, g)
        for f in g["flash_pts"]
    ]
    if outline_segs and (cu_segs or cu_regions or cu_flashes):
        best = None
        for (a1, a2), half_w in cu_segs:
            for b1, b2 in outline_segs:
                d = max(_seg_seg(a1, a2, b1, b2) - half_w, 0.0)
                best = d if best is None else min(best, d)
        for a1, a2 in cu_regions:
            for b1, b2 in outline_segs:
                d = _seg_seg(a1, a2, b1, b2)
                best = d if best is None else min(best, d)
        for f in cu_flashes:
            # 圆形焊盘用圆心距减半径；矩形/椭圆/RoundRect 焊盘用外接框精确边距，避免长条形板边焊盘被外接圆近似误判 BLOCK
            if f[2] == "C" and f[3]:
                r = f[3] / 2
                for b1, b2 in outline_segs:
                    d = max(_pt_seg((f[0], f[1]), b1, b2) - r, 0.0)
                    best = d if best is None else min(best, d)
            else:
                bx = _flash_bbox(f)
                for b1, b2 in outline_segs:
                    d = _seg_bbox(b1, b2, bx)
                    best = d if best is None else min(best, d)
        if best is not None:
            meas["min_copper_to_edge"] = round(best, 4)


def _check_annular(ctx):
    """孔环 / 过孔外径 / 孔边间隙 / 插件孔焊环（按正片铜层分别匹配同心焊盘，取最小焊环）。"""
    parsed, meas, notes = ctx.parsed, ctx.meas, ctx.notes
    # 4.3) 孔环：过孔/插件孔 与 各正片铜层焊盘外径（矩形/椭圆按短边 min(w,h) 判破环）
    cu_layers = [
        g["flash_pts"] for n, (_k, g) in parsed.items()
        if _k in ("copper", "inner") and not _is_neg_copper(n, g) and g["flash_pts"]
    ]
    via_pts, pth_pts = [], []
    for n, (_k, d) in parsed.items():
        if _k != "drill" or d["type"] != "plated":
            continue
        (via_pts if n.upper().endswith("_VIA.DRL") else pth_pts).extend(d["hit_pts"])
    if cu_layers and (via_pts or pth_pts) and meas.get("board_w"):
        drl_scale = _calib_scale(via_pts + pth_pts, meas["board_w"])
        if drl_scale != 1.0:
            notes.append(f"钻孔坐标按 ×{drl_scale:g} 校准到 mm（原始跨度与板框不符，请核对导出单位）")
        via_xy = {(round(x * drl_scale, 2), round(y * drl_scale, 2)) for x, y, _d in via_pts}
        th_pts = [(x, y, d) for x, y, d in pth_pts
                  if (round(x * drl_scale, 2), round(y * drl_scale, 2)) not in via_xy]

        def _pad_outer(f):
            if f[3] is not None:
                return f[3]
            if f[4] is not None and f[5] is not None:
                return min(f[4], f[5])  # 矩形/椭圆焊盘由短边决定是否破环
            return None

        # 为每层铜焊盘建空间桶哈希（桶宽 = max(2, ceil(_PAD_MATCH_MM*2))），查询同心焊盘从 O(V*P) 降至 O(V)
        cell = max(2, int(math.ceil(_PAD_MATCH_MM * 2)))
        cu_grids = []
        for flashes in cu_layers:
            gmap = {}
            for f in flashes:
                key = (int(math.floor(f[0] / cell)), int(math.floor(f[1] / cell)))
                gmap.setdefault(key, []).append(f)
            cu_grids.append(gmap)

        def _min_layer_outer(x, y):
            outers = []
            cx, cy = int(math.floor(x / cell)), int(math.floor(y / cell))
            for gmap in cu_grids:
                best = None
                for gx in (cx - 1, cx, cx + 1):
                    for gy in (cy - 1, cy, cy + 1):
                        for f in gmap.get((gx, gy), ()):
                            dd = math.hypot(f[0] - x, f[1] - y)
                            if best is None or dd < best[0]:
                                best = (dd, f)
                if best and best[0] <= _PAD_MATCH_MM:
                    o = _pad_outer(best[1])
                    if o is not None:
                        outers.append(o)
            return min(outers) if outers else None

        def _min_hole_edge_gap(pts):
            """按 X 排序 + Sweep-line 剪枝求两两孔边最小间隙（与全量遍历数学等价，大板 O(N log N)）。"""
            if len(pts) < 2:
                return None
            ordered = sorted((x * drl_scale, y * drl_scale, d) for x, y, d in pts)
            max_d = max(p[2] for p in ordered)
            best_g = None
            n_pts = len(ordered)
            for i in range(n_pts):
                x1, y1, d1 = ordered[i]
                for j in range(i + 1, n_pts):
                    x2, y2, d2 = ordered[j]
                    dx = x2 - x1
                    if best_g is not None and dx - max_d >= best_g:
                        break
                    g = math.hypot(dx, y2 - y1) - (d1 + d2) / 2
                    if best_g is None or g < best_g:
                        best_g = g
            return best_g

        via_diff, th_ring, miss_via, miss_th = [], [], 0, 0
        via_outers = []
        for x, y, dia in via_pts:
            outer = _min_layer_outer(x * drl_scale, y * drl_scale)
            if outer is None:
                miss_via += 1
            else:
                via_diff.append(outer - dia)
                via_outers.append(outer)
        # 没有 *_Via.DRL（旧版导出）时 PTH 里过孔与插件孔混在一起，无法区分，
        # 若强行按“插件孔焊环”判会把过孔算成 0.15mm 焊环而误报 BLOCK，故跳过并提示。
        if ctx.has_via_file:
            for x, y, dia in th_pts:
                outer = _min_layer_outer(x * drl_scale, y * drl_scale)
                if outer is None:
                    miss_th += 1
                else:
                    th_ring.append((outer - dia) / 2)
        elif pth_pts:
            notes.append("无 *_Via.DRL：过孔与插件孔未区分，未反推插件孔焊环（min_th_annular）")
        if via_diff:
            meas["min_via_outer_minus_drill"] = round(min(via_diff), 4)
        elif miss_via:
            notes.append(f"{miss_via} 个过孔未找到同心铜层焊盘（可能直连铜皮/铺铜），未反推孔环差")
        if via_outers:
            meas["min_via_outer"] = round(min(via_outers), 4)
        # 孔边到孔边间隙：两孔中心距 - 两半径之和（负值=孔重叠）
        min_vg = _min_hole_edge_gap(via_pts)
        if min_vg is not None:
            meas["min_via_hole_edge_gap"] = round(min_vg, 4)
        # 插件孔孔边到孔边间隙（与过孔同构）：两孔中心距 - 两半径之和（负值=孔重叠）
        min_tg = _min_hole_edge_gap(th_pts)
        if min_tg is not None:
            meas["min_th_hole_gap"] = round(min_tg, 4)
        if th_ring:
            meas["min_th_annular"] = round(min(th_ring), 4)
        elif miss_th:
            notes.append(f"{miss_th} 个插件孔未找到同心铜层焊盘，未反推焊环")


def _check_mask_bridge(ctx):
    """阻焊桥：焊盘开窗之间的最短间距（圆用圆心距减半径和），并补充铜层焊盘间距对照 LDI 1:1 口径。"""
    parsed, meas, notes, process = ctx.parsed, ctx.meas, ctx.notes, ctx.process
    #      via 与焊盘的间距属于孔环/孔到焊盘约束，不算焊盘阻焊桥（否则过孔贴焊盘会误报 BLOCK）。
    mask_gap, mask_where = None, None
    pos_gap, pos_where = None, None
    merged_pairs = 0
    for n, (_k, g) in parsed.items():
        if _k != "mask":
            continue
        # 按外接框 x0 升序排序做精确 Sweep-line 剪枝（数学结果与 O(N^2) 100% 等价）
        ordered = []
        for f in g["flash_pts"]:
            if "via" in (f[6] or "").lower():
                continue
            bx = _flash_bbox(f)
            ordered.append((bx[0], bx[1], bx[2], bx[3], f))
        ordered.sort(key=lambda it: it[0])
        n_b = len(ordered)
        for i in range(n_b):
            ax0, ay0, ax1, ay1, fa = ordered[i]
            for j in range(i + 1, n_b):
                bx0, by0, bx1, by1, fb = ordered[j]
                dx = bx0 - ax1
                # dx > 0 时必不可能重合(gap<=0)，若 dx >= 当前最小正间距则后续所有 j 必更大，精确 break
                if dx > 0 and pos_gap is not None and dx >= pos_gap:
                    break
                dy = max(0, by0 - ay1, ay0 - by1)
                if dy > 0 and pos_gap is not None and dy >= pos_gap:
                    continue
                gap = _flash_gap(fa, fb)
                if gap <= 0:
                    merged_pairs += 1
                elif pos_gap is None or gap < pos_gap:
                    pos_gap, pos_where = gap, n
                if mask_gap is None or gap < mask_gap:
                    mask_gap, mask_where = gap, n
    # 同步反推外层铜焊盘（非 Via）最小净距，便于对照嘉立创 LDI 1:1 焊盘间距口径
    cu_pad_gap = None
    for n, (_k, g) in parsed.items():
        if _k != "copper" or _is_neg_copper(n, g):
            continue
        ordered = []
        for f in g["flash_pts"]:
            if "via" in (f[6] or "").lower():
                continue
            bx = _flash_bbox(f)
            ordered.append((bx[0], bx[1], bx[2], bx[3], f))
        ordered.sort(key=lambda it: it[0])
        n_p = len(ordered)
        for i in range(n_p):
            ax0, ay0, ax1, ay1, fa = ordered[i]
            for j in range(i + 1, n_p):
                bx0, by0, bx1, by1, fb = ordered[j]
                dx = bx0 - ax1
                if cu_pad_gap is not None and dx >= cu_pad_gap:
                    break
                dy = max(0, by0 - ay1, ay0 - by1)
                if cu_pad_gap is not None and dy >= cu_pad_gap:
                    continue
                gcu = _flash_gap(fa, fb)
                if gcu > 0 and (cu_pad_gap is None or gcu < cu_pad_gap):
                    cu_pad_gap = gcu
    if mask_gap is not None:
        # 若全部相邻开窗存在刻意重叠连窗（如屏蔽脚/并联焊盘），保留独立开窗最小阻焊桥并显式提示连窗数量
        eff_gap = pos_gap if (mask_gap <= 0 and pos_gap is not None) else mask_gap
        eff_where = pos_where if (mask_gap <= 0 and pos_gap is not None) else mask_where
        meas["min_mask_bridge"] = round(eff_gap, 4)
        if merged_pairs:
            notes.append(
                f"阻焊层检出 {merged_pairs} 对重合/合并开窗（多为并联焊盘或屏蔽脚刻意连窗），已单独统计独立开窗最小阻焊桥≈{eff_gap:.3f}mm（{eff_where}）"
            )
        if cu_pad_gap is not None:
            notes.append(
                f"阻焊桥 LDI 1:1 口径对照：阻焊开窗净距≈{eff_gap:.3f}mm，对应外层铜焊盘净距≈{cu_pad_gap:.3f}mm（2025-06 起嘉立创按焊盘 1:1 制阻焊）"
            )
        if not (process or {}).get("mask_color"):
            notes.append(f"已反推最小阻焊桥≈{eff_gap:.3f}mm，但未声明 mask_color，阻焊桥阈值随油墨颜色变，规则暂不判定；请在 process.json 填 mask_color")
        notes.append(f"阻焊桥用焊盘开窗外接框近似（最窄处见 {eff_where}）；异形/大面积/过孔开窗未计入，以 EDA DRC 与工厂确认为准")


def _layer_side(name):
    """按扩展名/文件名判顶面或底面（GTO/GTS→top，GBO/GBS→bottom）。"""
    u = name.upper()
    if u.endswith((".GTO", ".GTS")) or "TOP" in u:
        return "top"
    if u.endswith((".GBO", ".GBS")) or "BOTTOM" in u:
        return "bottom"
    return "both"


def _check_silk_to_pad(ctx):
    """丝印到露铜焊盘间隙：按同面配对（GTO↔GTS、GBO↔GBS），不跨正反面误报。"""
    parsed, meas, notes = ctx.parsed, ctx.meas, ctx.notes
    # 4.5) 丝印到露铜焊盘间隙：同面丝印线段边缘 到 同面阻焊开窗外接框 的最短距离
    mask_by_side = {"top": [], "bottom": []}
    for n, (_k, g) in parsed.items():
        if _k != "mask":
            continue
        side = _layer_side(n)
        for target in (("top", "bottom") if side == "both" else (side,)):
            mask_by_side[target].extend(g["flash_pts"])
    silk_segs = [(n, _layer_side(n), s, g["seg_w"][i] if i < len(g["seg_w"]) else None)
                 for n, (_k, g) in parsed.items() if _k == "silk"
                 for i, s in enumerate(g["segments"])]
    if silk_segs and (mask_by_side["top"] or mask_by_side["bottom"]):
        # 预计算每面阻焊开窗外接框并按 x0 排序 + 记录最大宽度，支持二分滑窗精确剪枝
        indexed = {}
        for side_k in ("top", "bottom", "both"):
            raw_m = (mask_by_side["top"] + mask_by_side["bottom"]) if side_k == "both" else mask_by_side[side_k]
            arr = []
            max_w = 0
            for f in raw_m:
                bx = _flash_bbox(f)
                w_bx = bx[2] - bx[0]
                if w_bx > max_w:
                    max_w = w_bx
                arr.append((bx[0], bx, f))
            arr.sort(key=lambda it: it[0])
            indexed[side_k] = ([it[0] for it in arr], arr, max_w)

        sbest, swhere = None, None
        for sn, side, (a, b), w in silk_segs:
            if sbest is not None and sbest <= 0:
                break  # 已检出重叠下界 0，提前结束
            xs_m, arr_m, max_w = indexed[side]
            if not arr_m:
                continue
            half = (w / 2) if w else 0
            sb = (min(a[0], b[0]) - half, min(a[1], b[1]) - half,
                  max(a[0], b[0]) + half, max(a[1], b[1]) + half)
            if sbest is not None:
                lo = bisect.bisect_left(xs_m, sb[0] - sbest - max_w)
                hi = bisect.bisect_right(xs_m, sb[2] + sbest)
            else:
                lo, hi = 0, len(arr_m)
            for k in range(lo, hi):
                _x0, bx, f = arr_m[k]
                if sbest is not None and _bbox_gap(sb, bx) >= sbest:
                    continue
                d = _seg_flash_gap(a, b, half, f)
                if sbest is None or d < sbest:
                    sbest, swhere = d, (sn, f[6] if len(f) > 6 else "?")
                    if sbest <= 0:
                        break
        if sbest is not None:
            meas["min_silk_to_pad"] = round(max(sbest, 0), 4)
            if sbest <= 0:
                notes.append(f"丝印与阻焊开窗重叠（见 {swhere[0]} ↔ {swhere[1]}）：工厂会掏空该处丝印，位号/极性可能丢失")


def _collect_source(ctx):
    """导出时间与 EDA 版本（便于判断包是否陈旧）。"""
    files, notes = ctx.files, ctx.notes
    # 来源信息(便于判断是否陈旧)
    for n, b in files.items():
        m = re.search(r"G04 (EasyEDA Pro v[^,]+), ([\d-]+ [\d:]+)\*", decode(b)[:600])
        if m:
            notes.append(f"导出自 {m.group(1)}，时间 {m.group(2)}（请确认与当前设计版本一致）")
            break


def check_package(files, process):
    """复核一个 Gerber 包：按固定顺序跑各项检查，返回 (items, meas, notes, 推断层数)。

    顺序有依赖：_parse_all 必须先于其余（填充 ctx.parsed），
    _check_outline 必须先于 _check_annular（后者用 board_w 校准 DRL 尺度）。
    """
    ctx = _Ctx(files, process)
    _check_layers(ctx)
    _check_files(ctx)
    _parse_all(ctx)
    _check_outline(ctx)
    _derive_measures(ctx)
    _check_copper_edge(ctx)
    _check_annular(ctx)
    _check_mask_bridge(ctx)
    _check_silk_to_pad(ctx)
    _collect_source(ctx)
    return ctx.items, ctx.meas, ctx.notes, ctx.inferred_layers


def _load_uncovered():
    """UNCOVERED 由规范库的 coverage.none 生成。
    规则库是唯一真源：新增规则若忘了归类，GG19 会让测试失败，而不是静默漏项。"""
    d = sc.load_json(ROOT / "data" / "jlc-pcb-capabilities.json")
    return [f"{x['label']}({x['key']}，{x['reason']})" for x in d.get("coverage", {}).get("none", [])]


# 明确不评估的项：与规范库 coverage.none 一一对应（数据驱动，不在代码里手写清单）
UNCOVERED = _load_uncovered()


def main(argv=None):
    sc._utf8()
    ap = argparse.ArgumentParser(description="Gerber 导出包独立复核")
    ap.add_argument("package", help="Gerber zip 或已解压目录")
    ap.add_argument("--process", help="工艺声明 JSON；不提供则规范复核无法进行(BLOCKED)")
    ap.add_argument("--extra-measurements", help="补充实测值 JSON（如来自 EDA API 的线距/过孔等），用于补全覆盖")
    ap.add_argument("--structure-only", action="store_true", help="显式只做结构与格式检查，跳过规范复核")
    ap.add_argument("--strict", action="store_true", help="规范复核用严格模式：任何适用规则缺证据即 BLOCKED")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    try:
        files = read_package(a.package)
    except Exception as e:
        print(f"BLOCKED: 无法读取 {a.package}: {e}", file=sys.stderr)
        return 2
    try:
        process = sc.load_json(a.process) if a.process else None
    except (OSError, json.JSONDecodeError, ValueError) as e:
        print(f"BLOCKED: 无法读取 --process {a.process}: {e}", file=sys.stderr)
        return 2
    items, meas, notes, inferred = check_package(files, process)
    if a.extra_measurements:
        try:
            extra_raw = sc.load_json(a.extra_measurements)
        except (OSError, json.JSONDecodeError, ValueError) as e:
            print(f"BLOCKED: 无法读取 --extra-measurements {a.extra_measurements}: {e}", file=sys.stderr)
            return 2
        if not isinstance(extra_raw, dict):
            print("BLOCKED: --extra-measurements 必须为 JSON 对象", file=sys.stderr)
            return 2
        # 仅合并真实实测值：跳过 _ 说明键与 null 模板占位，防止覆盖从 Gerber 反推出来的有效测量值
        meas.update({k: v for k, v in extra_raw.items() if not k.startswith("_") and v is not None})

    spec_out, spec_code, spec_summary = None, 0, None
    if a.structure_only:
        notes.append("已指定 --structure-only：未做规范复核")
    elif not process:
        spec_code = 2
        notes.append("BLOCKED：未提供 --process，无法选择适用的工艺规则（不猜工艺）。请声明 layers/copper_oz/thickness_mm/surface 等。")
    else:
        sets = [(sc.load_json(sc.DATA / "jlc-pcb-capabilities.json"), "pcb")]
        if process.get("smt") in ("economy", "standard"):
            sets.append((sc.load_json(sc.DATA / "jlc-smt-capabilities.json"), "smt"))
        try:
            results, spec_summary, spec_code = sc.evaluate(process, meas, sets, partial=not a.strict)
            spec_out = sc.render(results, spec_summary, process, spec_code)
        except ValueError as e:
            spec_code = 2
            notes.append(f"BLOCKED：{e}")

    blocks = sum(1 for i in items if i["status"] == "BLOCK")
    code = 1 if (blocks or spec_code == 1) else (2 if spec_code == 2 else 0)

    if a.json:
        print(json.dumps({"structure": items, "measurements": meas, "notes": notes, "spec_summary": spec_summary,
                          "uncovered": UNCOVERED, "exit": code}, ensure_ascii=False, indent=2))
        return code
    print(f"包：{a.package}｜文件 {len(files)} 个｜推断层数 {inferred}")
    tagmap = {"BLOCK": "【阻断级】", "WARN": "【中风险】", "PASS": "  PASS  "}
    for i in sorted(items, key=lambda x: {"BLOCK": 0, "WARN": 1, "PASS": 2}[x["status"]]):
        print(f"{tagmap[i['status']]} {i['id']}：{i['msg']}")
    if not items:
        print("  PASS   文件结构与格式未发现问题")
    print("— 从文件反推的实测值：", json.dumps(meas, ensure_ascii=False))
    for n in notes:
        print("  注：", n)
    if spec_out:
        print("\n— 规范复核（嘉立创工艺库，仅覆盖可由文件反推的项）")
        print(spec_out)
    print("\n— 本脚本不评估（需 EDA API 或几何运算，不得视为通过）：" + "；".join(UNCOVERED))
    print({0: "结论：声明范围内无阻断（不代表可生产）", 1: "结论：存在阻断项，禁止导出放行",
           2: "结论：BLOCKED——缺工艺声明/无法解析/缺证据，不得视为通过"}[code])
    return code


if __name__ == "__main__":
    sys.exit(main())
