#!/usr/bin/env python3
"""嘉立创 DFM 客户端一键自动化检查与 dfm.zip 智能解析脚本（纯标准库）。

用途：
  1) run   ：在 Windows 下自动驱动本地嘉立创 DFM 客户端（dfmapp / dfmapp_submodule）：
             [可选 --from-eda 自动调用 export_gerber.py 导出 Gerber] → 置顶 DFM 窗口 →
             打开并导入 Gerber zip → 点击「执行PCB检查」并等待全量分析完成 →
             通过 Alt+F → E → D「导出DFM数据」到指定目录 → 校验并解析 dfm.zip。
  2) parse ：跨平台离线解析已导出的 dfm.zip（或 dfm.json），支持：
             - 结合 --gerber 自动读取 Drill_PTH_Through_Via.DRL 过滤「过孔误判为插件孔(pth_ar)」官方高频误报；
             - 区分高危核心制造红项与官方高频误报待核实项（tht2smd / coverage / pth_ar）；
             - 结合可选 --board-json（snapshot-board 产物）将 DFM 坐标反查到最近 EDA 器件位号与网络。

职责边界：
  - 本机已安装嘉立创 DFM 客户端时，制造几何类复检（线宽/线距/焊盘距焊盘/孔环/PTH孔到线/
    VIA到焊盘/孔落焊盘/阻焊桥/开窗露线/丝印距焊盘与孔/槽宽/无连接过孔）以嘉立创 DFM 结果为准，
    不再与离线近似脚本（gerber_guard 几何反推 / check-silkscreen）产生双套口径冲突。
  - 本脚本只读分析与本地导出，永不自动下单、永不自动上传。

退出码（与本 skill 统一）：
  0 = 分析与解析完成，高危核心制造项（剔除已证实过孔误报后）无红项阻断
  1 = 检出高危核心制造红项（BLOCK，详见输出表格与 --json-out）
  2 = 环境/输入/客户端通道阻断（BLOCKED，如非 Windows、未找到 DFM 客户端、超时、文件损坏）
"""
import argparse
import json
import math
import platform
import re
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
MIL_TO_MM = 0.0254
MM_TO_MIL = 1.0 / MIL_TO_MM

# 线路/阻焊/钻孔中直接影响可制造性/良率的类别（按 dfm.json 的 action name 区分）
CORE_MFG_ACTIONS = {"jlc_analysis_signal", "jlc_analysis_sm", "jlc_analysis_drill"}
SILK_ACTIONS = {"jlc_analysis_ss"}
# 官方说明中易机械误报、需人工甄别而不应与短路/断线硬伤混报的检测项
ADVISORY_CATEGORIES = {
    "tht2smd": "官方说明：螺丝安装孔或误识别焊盘常误报，且仅影响波峰焊治具",
    "coverage": "官方说明：程序不判网络，同网出线会机械误报，请重点核查异网露线",
}
KNOWN_NOTES = {
    "pth_ar": "官方说明：Gerber 丢失属性常把过孔误判为插件孔报红，确认是过孔可忽略",
    "via2pad": "请区分 QFN 中心散热焊盘(EPAD)过孔与普通贴片焊盘擦边/盘中过孔",
    "hole_on_pad": "官方说明：树脂塞孔盘中孔工艺可忽略，普通盖油工艺需防吸锡虚焊",
    "acute_line": "官方说明：新手提示，工厂可生产",
    "via_2_pth": "官方说明：仅树脂塞孔工艺需关注，非塞孔可忽略",
    "via_stub": "官方说明：仅提醒作用，非刻意散热/测试孔建议清理",
}


def _utf8():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass


def _meas_value_mil(meas_item):
    """从单条 meas 记录提取实测数值（单位 mil）；无明确数值返回 None。"""
    sh = meas_item.get("meas_shape")
    if isinstance(sh, list):
        if len(sh) >= 5 and sh[2] == "L":
            try:
                return math.hypot(float(sh[3]) - float(sh[0]), float(sh[4]) - float(sh[1]))
            except (TypeError, ValueError):
                return None
        if len(sh) >= 4 and sh[0] == "CIRCLE":
            try:
                return float(sh[3])
            except (TypeError, ValueError):
                return None
    return None


def _meas_coord_mil(meas_item):
    """提取代表坐标 (x_mil, y_mil)，便于定位回查。"""
    sh = meas_item.get("meas_shape")
    if isinstance(sh, list):
        if len(sh) >= 5 and sh[2] == "L":
            try:
                return [round(float(sh[0]), 2), round(float(sh[1]), 2)]
            except (TypeError, ValueError):
                return None
        if len(sh) >= 3 and sh[0] == "CIRCLE":
            try:
                return [round(float(sh[1]), 2), round(float(sh[2]), 2)]
            except (TypeError, ValueError):
                return None
    return None


def extract_via_coords_from_gerber(gerber_zip):
    """从 Gerber zip 中的 Drill_PTH_Through_Via.DRL 提取过孔中心坐标集合（单位 mil）。"""
    if not gerber_zip:
        return []
    p = Path(gerber_zip)
    if not p.is_file():
        return []
    try:
        with zipfile.ZipFile(p, "r") as zf:
            via_name = next((n for n in zf.namelist() if n.lower().endswith("_via.drl") or "via.drl" in n.lower()), None)
            if not via_name:
                return []
            text = zf.read(via_name).decode("utf-8", errors="ignore")
    except (OSError, zipfile.BadZipFile):
        return []

    is_metric = "METRIC" in text.upper()
    scale = MM_TO_MIL if is_metric else 1000
    # 探测坐标小数位（常见 3:3 / 4:5 / 2:6，若含小数点则直接 float）
    coords = []
    # 解析 Excellon 坐标行：X123.45Y67.89 或 X123450Y67890（默认 3 位小数 mm 或 4 位小数 in）
    fmt_dec = 3 if is_metric else 4
    m_fmt = re.search(r"FMAT|METRIC,TZ|INCH,TZ|;FILE_FORMAT=(\d+):(\d+)", text, re.IGNORECASE)
    if m_fmt and m_fmt.lastindex and m_fmt.lastindex >= 2:
        fmt_dec = int(m_fmt.group(2))
    coord_re = re.compile(r"^X([+-]?[\d.]+)Y([+-]?[\d.]+)$", re.IGNORECASE)
    for raw_ln in text.splitlines():
        ln = raw_ln.strip()
        m = coord_re.match(ln)
        if not m:
            continue
        xs, ys = m.group(1), m.group(2)
        try:
            xv = float(xs) if "." in xs else float(xs) / (10 ** fmt_dec)
            yv = float(ys) if "." in ys else float(ys) / (10 ** fmt_dec)
        except ValueError:
            continue
        coords.append((xv * scale, yv * scale))
    return coords


def _is_near_any_point(coord_mil, points_mil, tol_mil=25):
    if not coord_mil or not points_mil:
        return False
    x, y = coord_mil[0], coord_mil[1]
    t2 = tol_mil * tol_mil
    for px, py in points_mil:
        dx = x - px
        dy = y - py
        if dx * dx + dy * dy <= t2:
            return True
    return False


def _extract_gko_origin_mil(data):
    """从 dfm.json 的 files 中提取板框层(GKO)左下角坐标（单位 mil），用于与 EDA board_bbox 精确对齐。"""
    for f in data.get("files") or []:
        fname = str(f.get("file") or "").lower()
        if "outline" in fname or fname.endswith(".gko"):
            bb = f.get("boundbox") or {}
            if isinstance(bb.get("left"), (int, float)) and isinstance(bb.get("bottom"), (int, float)):
                return float(bb["left"]) * 1000, float(bb["bottom"]) * 1000
    return 0.0, 0.0


def _load_board_index(board_json_path):
    """加载 snapshot-board 产出的 board.json，建立坐标反查索引（含焊盘/器件/走线/过孔）。"""
    if not board_json_path:
        return None
    p = Path(board_json_path)
    if not p.is_file():
        return None
    try:
        b = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return None
    bb = b.get("board_bbox")
    if isinstance(bb, (list, tuple)) and len(bb) >= 2:
        ox, oy = float(bb[0]), float(bb[1])
    elif isinstance(bb, dict):
        ox = float(bb.get("min_x", 0.0)) if isinstance(bb.get("min_x"), (int, float)) else 0.0
        oy = float(bb.get("min_y", 0.0)) if isinstance(bb.get("min_y"), (int, float)) else 0.0
    else:
        ox, oy = 0.0, 0.0
    pads = []
    holes = []
    seen_hole_ids = set()
    raw_pads = b.get("pads") or b.get("pad_centers") or []
    for pad in raw_pads:
        if isinstance(pad.get("x"), (int, float)) and isinstance(pad.get("y"), (int, float)):
            pw = pad.get("w") if isinstance(pad.get("w"), (int, float)) else pad.get("width_mil")
            ph = pad.get("h") if isinstance(pad.get("h"), (int, float)) else pad.get("height_mil")
            phole = pad.get("hole") if isinstance(pad.get("hole"), (int, float)) else pad.get("hole_dia_mil")
            pid = str(pad.get("id") or "")
            pobj = {
                "x": float(pad["x"]),
                "y": float(pad["y"]),
                "id": pid,
                "designator": pad.get("designator") or pad.get("ref") or "",
                "net": pad.get("net") or "",
                "layer": pad.get("layer"),
                "w": float(pw) if isinstance(pw, (int, float)) else 0,
                "h": float(ph) if isinstance(ph, (int, float)) else 0,
                "hole": float(phole) if isinstance(phole, (int, float)) else 0,
                "plated": bool(pad.get("plated", True)),
                "locked": bool(pad.get("locked", False)),
                "rotation": float(pad.get("rotation") or 0) if isinstance(pad.get("rotation"), (int, float)) else 0,
                "is_th": bool(pad.get("is_th", False)),
            }
            pads.append(pobj)
    for h in b.get("holes") or []:
        if isinstance(h.get("x"), (int, float)) and isinstance(h.get("y"), (int, float)):
            hd = h.get("hole_dia_mil") if isinstance(h.get("hole_dia_mil"), (int, float)) else h.get("diameter")
            hid = str(h.get("id") or "")
            if hid:
                seen_hole_ids.add(hid)
            holes.append({
                "id": hid,
                "kind": str(h.get("kind") or "hole"),
                "net": h.get("net") or "",
                "x": float(h["x"]),
                "y": float(h["y"]),
                "hole_mil": float(hd) if isinstance(hd, (int, float)) else 0,
                "locked": bool(h.get("locked", False)),
            })
    for pad in pads:
        if pad["hole"] > 0 and (not pad["id"] or pad["id"] not in seen_hole_ids):
            holes.append({
                "id": pad["id"],
                "kind": "pad_hole" if pad["plated"] else "npth_pad_hole",
                "net": pad["net"],
                "x": pad["x"],
                "y": pad["y"],
                "hole_mil": pad["hole"],
                "locked": pad["locked"],
            })
    # 用 pad.plated 补充 holes 中的电镀属性
    pad_plated_map = {p["id"]: p["plated"] for p in pads if p["id"]}
    for h in holes:
        h["plated"] = pad_plated_map.get(h["id"], h["kind"] != "npth_pad_hole")
    comps = []
    for c in b.get("components") or []:
        if isinstance(c.get("x"), (int, float)) and isinstance(c.get("y"), (int, float)):
            comps.append((float(c["x"]), float(c["y"]), c.get("designator") or c.get("ref") or ""))
    vias = []
    for v in b.get("vias") or b.get("via_centers") or []:
        if isinstance(v.get("x"), (int, float)) and isinstance(v.get("y"), (int, float)):
            vh = v.get("hole") if isinstance(v.get("hole"), (int, float)) else v.get("hole_dia_mil")
            vo = v.get("dia") if isinstance(v.get("dia"), (int, float)) else v.get("outer_dia_mil")
            vias.append((
                float(v["x"]), float(v["y"]), str(v.get("id") or ""), v.get("net") or "",
                bool(v.get("locked", False)),
                float(vh) if isinstance(vh, (int, float)) else 0,
                float(vo) if isinstance(vo, (int, float)) else 0,
            ))
    tracks = []
    for t in b.get("tracks") or b.get("lines") or []:
        if all(isinstance(t.get(k), (int, float)) for k in ("x1", "y1", "x2", "y2")):
            tw = t.get("width_mil") if isinstance(t.get("width_mil"), (int, float)) else t.get("w")
            tracks.append((
                float(t["x1"]), float(t["y1"]), float(t["x2"]), float(t["y2"]),
                str(t.get("id") or ""), t.get("net") or "", t.get("layer"),
                float(tw) if isinstance(tw, (int, float)) else 0,
            ))
    pour_net_layers = set()
    for pr in b.get("pours") or []:
        if pr.get("layer") is not None and pr.get("net"):
            pour_net_layers.add((int(pr["layer"]), str(pr["net"])))
    return {
        "eda_min_x": ox,
        "eda_min_y": oy,
        "pads": pads,
        "holes": holes,
        "comps": comps,
        "vias": vias,
        "tracks": tracks,
        "pour_net_layers": pour_net_layers,
    }


def _pt_seg_dist2(px, py, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 == 0:
        return (px - x1) ** 2 + (py - y1) ** 2
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    qx, qy = x1 + t * dx, y1 + t * dy
    return (px - qx) ** 2 + (py - qy) ** 2


def _lookup_nearest_eda(coord_mil, board_idx, gko_origin_mil=(0.0, 0.0), max_dist_mil=120):
    """将 DFM 坐标经 GKO→EDA 原点精确校准后反查最近的 EDA 绝对坐标、图元 ID、器件位号与网络。"""
    if not coord_mil or not board_idx:
        return None
    ex = float(coord_mil[0]) - gko_origin_mil[0] + board_idx["eda_min_x"]
    ey = float(coord_mil[1]) - gko_origin_mil[1] + board_idx["eda_min_y"]
    out = {"eda_coord_mil": [round(ex, 2), round(ey, 2)]}

    best_via = None
    bv_d2 = max_dist_mil * max_dist_mil
    for vx, vy, vid, vnet, vlock, _vh, _vo in board_idx["vias"]:
        d2 = (ex - vx) ** 2 + (ey - vy) ** 2
        if d2 < bv_d2:
            bv_d2 = d2
            best_via = {"via_id": vid, "net": vnet, "locked": vlock, "dist_mil": round(math.sqrt(d2), 1)}
    if best_via and best_via["dist_mil"] <= 25:
        out["via"] = best_via

    best_trk = None
    bt_d2 = max_dist_mil * max_dist_mil
    for x1, y1, x2, y2, tid, tnet, tlyr, _tw in board_idx["tracks"]:
        d2 = _pt_seg_dist2(ex, ey, x1, y1, x2, y2)
        if d2 < bt_d2:
            bt_d2 = d2
            best_trk = {"track_id": tid, "net": tnet, "layer": tlyr, "dist_mil": round(math.sqrt(d2), 1)}
    if best_trk and best_trk["dist_mil"] <= 25:
        out["track"] = best_trk

    best_pad = None
    bp_d2 = max_dist_mil * max_dist_mil
    for pad in board_idx["pads"]:
        d2 = (ex - pad["x"]) ** 2 + (ey - pad["y"]) ** 2
        if d2 < bp_d2:
            bp_d2 = d2
            best_pad = {"pad_id": pad["id"], "designator": pad["designator"], "net": pad["net"], "dist_mil": round(math.sqrt(d2), 1)}
    if best_pad:
        out["designator"] = best_pad["designator"]
        out["net"] = best_pad["net"]
        out["dist_mil"] = best_pad["dist_mil"]
    else:
        best_c = None
        bc_d2 = max_dist_mil * max_dist_mil
        for cx, cy, des in board_idx["comps"]:
            d2 = (ex - cx) ** 2 + (ey - cy) ** 2
            if d2 < bc_d2:
                bc_d2 = d2
                best_c = (des, round(math.sqrt(d2), 1))
        if best_c:
            out["designator"] = best_c[0]
            out["net"] = ""
            out["dist_mil"] = best_c[1]
    if not out.get("net"):
        if out.get("track") and out["track"].get("net"):
            out["net"] = out["track"]["net"]
        elif out.get("via") and out["via"].get("net"):
            out["net"] = out["via"]["net"]
    return out


def load_dfm_json(path):
    """读取 dfm.zip 或 dfm.json，返回解析后的 dict。"""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"未找到 DFM 结果文件：{p}")
    if p.suffix.lower() == ".zip":
        with zipfile.ZipFile(p, "r") as zf:
            bad = zf.testzip()
            if bad:
                raise ValueError(f"dfm.zip 损坏（坏文件：{bad}）")
            target = next((n for n in zf.namelist() if n.lower().endswith("dfm.json")), None)
            if not target:
                raise ValueError(f"{p.name} 中未找到 dfm.json")
            return json.loads(zf.read(target).decode("utf-8-sig"))
    return json.loads(p.read_text(encoding="utf-8-sig"))


def _load_waivers(waivers_path):
    """读取用户/工程师确认的合法工程豁免清单 JSON：{waivers: [{category, reason}]}。"""
    if not waivers_path:
        return {}
    p = Path(waivers_path)
    if not p.is_file():
        raise FileNotFoundError(f"未找到豁免清单文件：{p}")
    raw = json.loads(p.read_text(encoding="utf-8-sig"))
    items = raw.get("waivers") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    out = {}
    for w in items or []:
        if isinstance(w, dict) and w.get("category"):
            out[str(w["category"]).strip()] = str(w.get("reason") or "已核实为合法工程设计豁免").strip()
    return out


def parse_dfm_data(data, include_silk_as_block=False, via_coords_mil=None, board_idx=None, waivers=None):
    """将 dfm.json 汇总为结构化报告，执行官方误报过滤、工程豁免与分级判定（PASS / PASS_WITH_WARN / BLOCK）。"""
    via_coords_mil = via_coords_mil or []
    waivers = waivers or {}
    gko_origin_mil = _extract_gko_origin_mil(data)
    base = (data.get("check") or {}).get("board_base_info") or {}
    size = base.get("size") or {}
    drill_sum = base.get("drill_sum") or {}
    holes_info = drill_sum.get("holes") or {}
    slots_info = drill_sum.get("slots") or {}

    board_info = {
        "layers": base.get("cu_layers"),
        "thickness_mm": base.get("board_thickness"),
        "size_mm": [
            round(float(size["x"]) * 25.4, 2) if isinstance(size.get("x"), (int, float)) else None,
            round(float(size["y"]) * 25.4, 2) if isinstance(size.get("y"), (int, float)) else None,
        ],
        "min_line_width_mm": round(float(base["min_line_width"]) * 25.4, 4)
        if isinstance(base.get("min_line_width"), (int, float)) else None,
        "min_line_spacing_mm": round(float(base["min_line_spacing"]) * 25.4, 4)
        if isinstance(base.get("min_line_spacing"), (int, float)) else None,
        "min_line_spacing_from": base.get("min_line_spacing_from"),
        "min_drill_mm": round(float(holes_info["min_dia"]) * 25.4, 4)
        if isinstance(holes_info.get("min_dia"), (int, float)) else None,
        "min_ring_mm": round(float(holes_info["min_ring"]) * 25.4, 4)
        if isinstance(holes_info.get("min_ring"), (int, float)) else None,
        "total_holes": holes_info.get("total"),
        "total_npth": holes_info.get("total_npth"),
        "total_slots": slots_info.get("total"),
        "has_bga": base.get("has_bga"),
    }

    sections = []
    core_red_items = []
    advisory_red_items = []
    filtered_fp_items = []
    waived_items = []
    silk_red_items = []
    warn_items = []

    for act in data.get("actions") or []:
        act_name = act.get("name") or ""
        act_desc = act.get("description") or act_name
        cats = act.get("categories") or []
        results = act.get("results") or []
        if not results:
            continue

        orig_sum = {}
        sample_cnt = {}
        min_val = {}
        sample_red_cnt = {}
        sample_orange_cnt = {}
        via_fp_cnt = {}
        non_via_red_cnt = {}
        worst_examples = {}
        unique_coords = {}
        vip_stats = {}

        for lr in results:
            layer = lr.get("layer") or ""
            layer_num = _layer_name_to_num(layer)
            for t in (lr.get("truncate") or []):
                cn = t.get("cat_num")
                if cn is not None:
                    orig_sum[cn] = orig_sum.get(cn, 0) + int(t.get("orig_num", 0))
            for m in (lr.get("meas") or []):
                cn = m.get("cat_num")
                if cn is None or cn >= len(cats):
                    continue
                cat_key = cats[cn].get("name") or ""
                sample_cnt[cn] = sample_cnt.get(cn, 0) + 1
                val = _meas_value_mil(m)
                coord = _meas_coord_mil(m)
                if coord:
                    unique_coords.setdefault(cn, set()).add((round(coord[0]), round(coord[1])))
                if cat_key == "hole_on_pad" and coord and board_idx:
                    ex_v = float(coord[0]) - gko_origin_mil[0] + board_idx["eda_min_x"]
                    ey_v = float(coord[1]) - gko_origin_mil[1] + board_idx["eda_min_y"]
                    vinfo = _classify_via_in_pad(ex_v, ey_v, layer_num, m.get("name1"), m.get("name2"), board_idx, layers_count=board_info.get("layers"))
                    st = vip_stats.setdefault(cn, {"epad": 0, "fine_pitch": 0, "normal_smd": 0, "other": 0})
                    dg = vinfo.get("diagnosis")
                    if dg == "EPAD_THERMAL_VIA":
                        st["epad"] += 1
                    elif dg == "FINE_PITCH_PAD_PIERCED":
                        st["fine_pitch"] += 1
                    elif dg == "NORMAL_SMD_VIA_IN_PAD":
                        st["normal_smd"] += 1
                    else:
                        st["other"] += 1
                rng = cats[cn].get("range")
                is_red_sample = isinstance(rng, list) and len(rng) >= 2 and val is not None and val < float(rng[0])

                # 过孔误判为插件孔(pth_ar)与覆铜 8mil(r8) 描边假阳性(line2line_same)过滤
                is_via_fp = False
                if cat_key == "pth_ar" and via_coords_mil and _is_near_any_point(coord, via_coords_mil):
                    is_via_fp = True
                    via_fp_cnt[cn] = via_fp_cnt.get(cn, 0) + 1
                elif cat_key == "line2line_same" and is_red_sample and coord and board_idx:
                    ex_l = float(coord[0]) - gko_origin_mil[0] + board_idx["eda_min_x"]
                    ey_l = float(coord[1]) - gko_origin_mil[1] + board_idx["eda_min_y"]
                    has_r8_l = (m.get("name1") == "r8" or m.get("name2") == "r8")
                    if has_r8_l and layer_num is not None:
                        close_nets = {}
                        for x1, y1, x2, y2, _tid, tnet, tlyr, tw in board_idx["tracks"]:
                            if tlyr is not None and int(tlyr) != layer_num:
                                continue
                            ed = math.sqrt(_pt_seg_dist2(ex_l, ey_l, x1, y1, x2, y2)) - (tw / 2)
                            if ed <= 12:
                                close_nets[tnet] = close_nets.get(tnet, 0) + 1
                        if len(close_nets) == 1:
                            only_net, only_cnt = next(iter(close_nets.items()))
                            if only_cnt == 1 and (layer_num, only_net) in board_idx.get("pour_net_layers", set()):
                                is_via_fp = True
                                via_fp_cnt[cn] = via_fp_cnt.get(cn, 0) + 1
                    if not is_via_fp:
                        non_via_red_cnt[cn] = non_via_red_cnt.get(cn, 0) + 1
                elif is_red_sample:
                    non_via_red_cnt[cn] = non_via_red_cnt.get(cn, 0) + 1

                if val is not None:
                    if cn not in min_val or val < min_val[cn]:
                        min_val[cn] = val
                        ex = {
                            "layer": layer,
                            "val_mil": round(val, 2),
                            "val_mm": round(val * MIL_TO_MM, 4),
                            "coord_mil": coord,
                            "name1": m.get("name1"),
                            "name2": m.get("name2"),
                        }
                        near_eda = _lookup_nearest_eda(coord, board_idx, gko_origin_mil=gko_origin_mil)
                        if near_eda:
                            ex["eda_nearest"] = near_eda
                        worst_examples[cn] = ex
                    if isinstance(rng, list) and len(rng) >= 2:
                        if val < float(rng[0]):
                            sample_red_cnt[cn] = sample_red_cnt.get(cn, 0) + 1
                        elif val < float(rng[1]):
                            sample_orange_cnt[cn] = sample_orange_cnt.get(cn, 0) + 1
                else:
                    if cn not in worst_examples:
                        ex = {
                            "layer": layer,
                            "coord_mil": coord,
                            "name1": m.get("name1"),
                            "name2": m.get("name2"),
                        }
                        near_eda = _lookup_nearest_eda(coord, board_idx, gko_origin_mil=gko_origin_mil)
                        if near_eda:
                            ex["eda_nearest"] = near_eda
                        worst_examples[cn] = ex

        sec_items = []
        for idx, cat in enumerate(cats):
            if idx not in orig_sum and idx not in sample_cnt:
                continue
            total = orig_sum.get(idx, sample_cnt.get(idx, 0))
            if total <= 0:
                continue
            cat_key = cat.get("name") or ""
            rng = cat.get("range")
            mn = min_val.get(idx)
            s_red = sample_red_cnt.get(idx, 0)
            s_org = sample_orange_cnt.get(idx, 0)
            s_cnt = sample_cnt.get(idx, 0)
            v_fp = via_fp_cnt.get(idx, 0)
            nv_red = non_via_red_cnt.get(idx, 0)

            if isinstance(rng, list) and len(rng) >= 2 and mn is not None:
                if mn < float(rng[0]) or s_red > 0:
                    severity = "RED"
                elif mn < float(rng[1]) or s_org > 0:
                    severity = "ORANGE"
                else:
                    severity = "GREEN"
            else:
                severity = "ORANGE"

            note = ADVISORY_CATEGORIES.get(cat_key) or KNOWN_NOTES.get(cat_key)
            # 若 pth_ar 全部样本点均命中已知过孔，或 line2line_same 全部红项均为覆铜 8mil 描边假阳性，降级为已滤误报
            if cat_key == "pth_ar" and severity == "RED" and via_coords_mil and v_fp > 0 and nv_red == 0:
                severity = "FILTERED_FP"
                note = f"已按 Drill_PTH_Through_Via.DRL 自动证实：全部 {v_fp}/{s_cnt} 处采样红项均为过孔误判为插件孔（按官方说明可忽略）"
            elif cat_key == "line2line_same" and severity == "RED" and board_idx and v_fp > 0 and nv_red == 0:
                severity = "FILTERED_FP"
                note = f"已按 board.json 覆铜层自动证实：全部 {v_fp} 处采样红项均为 EDA 导出同网络覆铜 8mil(r8) 描边假阳性（非双走线过近，可忽略）"

            if cat_key == "via_stub" and idx in unique_coords and len(unique_coords[idx]) < total:
                note = f"按坐标去重实为 {len(unique_coords[idx])} 个唯一过孔（DFM 在 PTH/Via 两份钻孔文件中重复计数）；" + (note or "")

            vip_breakdown = None
            if cat_key == "hole_on_pad" and idx in vip_stats:
                st = vip_stats[idx]
                risky = st["fine_pitch"] + st["normal_smd"]
                vip_breakdown = {
                    "epad_thermal_via_sampled": st["epad"],
                    "fine_pitch_pierced_sampled": st["fine_pitch"],
                    "normal_smd_via_in_pad_sampled": st["normal_smd"],
                    "high_risk_sampled": risky,
                }
                if risky > 0 and (board_info.get("layers") is None or int(board_info.get("layers")) <= 4):
                    note = (
                        f"{board_info.get('layers') or '低'}层常规板高危盘中孔拆分（采样 {s_cnt} 处）："
                        f"普通贴片高危 {risky} 处（含细脚打穿 {st['fine_pitch']} 处，易回流吸锡立碑/虚焊，建议移出焊盘）、"
                        f"合法大散热盘 EPAD {st['epad']} 处（可豁免）；仅树脂塞孔盘中孔工艺可忽略"
                    )

            if cat_key in waivers and severity in ("RED", "ORANGE"):
                severity = "WAIVED"
                note = f"工程豁免：{waivers[cat_key]}"

            entry = {
                "action": act_name,
                "action_desc": act_desc,
                "category": cat_key,
                "title": cat.get("title") or cat_key,
                "total_count": total,
                "unique_coord_count": len(unique_coords.get(idx) or ()),
                "sampled_count": s_cnt,
                "sampled_red": s_red,
                "sampled_orange": s_org,
                "via_fp_filtered": v_fp,
                "min_val_mil": round(mn, 2) if mn is not None else None,
                "min_val_mm": round(mn * MIL_TO_MM, 4) if mn is not None else None,
                "range_mil": rng,
                "severity": severity,
                "note": note,
                "worst_example": worst_examples.get(idx),
            }
            if vip_breakdown is not None:
                entry["via_in_pad_breakdown"] = vip_breakdown
            sec_items.append(entry)
            if severity == "WAIVED":
                waived_items.append(entry)
            elif severity == "FILTERED_FP":
                filtered_fp_items.append(entry)
            elif severity == "RED":
                if act_name in SILK_ACTIONS:
                    silk_red_items.append(entry)
                elif cat_key in ADVISORY_CATEGORIES:
                    advisory_red_items.append(entry)
                elif act_name in CORE_MFG_ACTIONS:
                    core_red_items.append(entry)
                else:
                    core_red_items.append(entry)
            elif severity == "ORANGE":
                warn_items.append(entry)

        if sec_items:
            sections.append({"action": act_name, "description": act_desc, "items": sec_items})

    if not sections and board_info.get("min_line_width_mm") is None:
        raise ValueError(
            "DFM 分析结果为空（线路/阻焊/丝印/钻孔模块均无有效检测记录且最小线宽缺失），"
            "说明「执行PCB检查」未真正完成，按 Fail-Closed 原则拒绝判 PASS"
        )

    has_block = bool(core_red_items) or (include_silk_as_block and bool(silk_red_items))
    overall = "BLOCK" if has_block else ("PASS_WITH_WARN" if (warn_items or advisory_red_items or silk_red_items) else "PASS")

    return {
        "overall": overall,
        "board_info": board_info,
        "via_filter_enabled": bool(via_coords_mil),
        "eda_lookup_enabled": bool(board_idx),
        "core_red_count": len(core_red_items),
        "advisory_red_count": len(advisory_red_items),
        "filtered_fp_count": len(filtered_fp_items),
        "waived_count": len(waived_items),
        "silk_red_count": len(silk_red_items),
        "warn_count": len(warn_items),
        "core_red_items": core_red_items,
        "advisory_red_items": advisory_red_items,
        "filtered_fp_items": filtered_fp_items,
        "waived_items": waived_items,
        "silk_red_items": silk_red_items,
        "warn_items": warn_items,
        "sections": sections,
    }


def render_report(rep):
    """格式化终端可读摘要。"""
    bi = rep["board_info"]
    lines = []
    sz = bi.get("size_mm") or [None, None]
    lines.append(
        f"板卡概述：{bi.get('layers')}层｜尺寸 {sz[0]}×{sz[1]} mm｜板厚 {bi.get('thickness_mm')} mm｜"
        f"最小线宽 {bi.get('min_line_width_mm')} mm｜最小线距 {bi.get('min_line_spacing_mm')} mm({bi.get('min_line_spacing_from')})｜"
        f"最小孔径 {bi.get('min_drill_mm')} mm｜最小孔环 {bi.get('min_ring_mm')} mm｜孔数 {bi.get('total_holes')}(NPTH {bi.get('total_npth')})/槽 {bi.get('total_slots')}"
    )
    tag_map = {
        "RED": "【高危红项】",
        "FILTERED_FP": "【已滤误报】",
        "WAIVED": "【工程豁免】",
        "ORANGE": "【一般提示】",
        "GREEN": "  正常    ",
    }
    for sec in rep["sections"]:
        lines.append(f"\n— {sec['description']} ({sec['action']})")
        for it in sec["items"]:
            cat_key = it["category"]
            if it["severity"] == "RED" and cat_key in ADVISORY_CATEGORIES:
                tag = "【待核误报】"
            else:
                tag = tag_map.get(it["severity"], it["severity"])
            mn_s = f"{it['min_val_mil']}mil ({it['min_val_mm']}mm)" if it["min_val_mil"] is not None else "-"
            ex = it.get("worst_example") or {}
            loc = f" @({ex['coord_mil'][0]},{ex['coord_mil'][1]})mil {ex.get('layer','')}" if ex.get("coord_mil") else ""
            eda = ex.get("eda_nearest")
            eda_parts = []
            if eda:
                if eda.get("eda_coord_mil"):
                    eda_parts.append(f"EDA({eda['eda_coord_mil'][0]},{eda['eda_coord_mil'][1]})")
                if eda.get("track"):
                    eda_parts.append(f"line={eda['track']['track_id']}")
                if eda.get("via"):
                    eda_parts.append(f"via={eda['via']['via_id']}{'(锁)' if eda['via'].get('locked') else ''}")
                if eda.get("designator") or eda.get("net"):
                    eda_parts.append(f"{eda.get('designator','')} {eda.get('net','')}".strip())
            eda_s = (" [" + " ".join(eda_parts) + "]") if eda_parts else ""
            lines.append(
                f"  {tag} {it['title']:<14} | 总数={it['total_count']:<5} | 最小实测={mn_s:<20} | 阈值(mil)={it['range_mil']}{loc}{eda_s}"
            )
            if it.get("note") and (it["severity"] in ("RED", "FILTERED_FP", "WAIVED") or (it.get("via_in_pad_breakdown") or {}).get("high_risk_sampled", 0) > 0):
                lines.append(f"            注：{it['note']}")
    lines.append(
        f"\n结论：{rep['overall']}（高危制造红项 {rep['core_red_count']} 项｜待核误报红项 {rep['advisory_red_count']} 项｜"
        f"已滤过孔误报 {rep['filtered_fp_count']} 项｜工程豁免 {rep.get('waived_count', 0)} 项｜丝印红项 {rep['silk_red_count']} 项｜一般提示 {rep['warn_count']} 项）"
    )
    return "\n".join(lines)


PS_AUTOMATION_SCRIPT = r'''
param(
    [Parameter(Mandatory=$true)][string]$GerberZip,
    [Parameter(Mandatory=$true)][string]$OutDir,
    [string]$DfmExe = "",
    [int]$TimeoutSec = 300
)
$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.Windows.Forms, UIAutomationClient, UIAutomationTypes
Add-Type @"
using System;
using System.Text;
using System.Runtime.InteropServices;
using System.Collections.Generic;
public class JlcDfmWin {
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);
    [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int X, int Y);
    [DllImport("user32.dll")] public static extern void mouse_event(uint dwFlags, uint dx, uint dy, uint dwData, UIntPtr dwExtraInfo);
    [DllImport("user32.dll")] public static extern void keybd_event(byte bVk, byte bScan, uint dwFlags, UIntPtr dwExtraInfo);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);
    public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);
    [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr parent, EnumWindowsProc cb, IntPtr lParam);
    [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr hWnd, StringBuilder lpClassName, int nMaxCount);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr FindWindowEx(IntPtr parent, IntPtr after, string cls, string title);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr SendMessage(IntPtr hWnd, uint Msg, IntPtr wParam, string lParam);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr SendMessage(IntPtr hWnd, uint Msg, IntPtr wParam, IntPtr lParam);
    [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hWnd, uint Msg, IntPtr wParam, IntPtr lParam);
    [DllImport("imm32.dll")] public static extern IntPtr ImmGetDefaultIMEWnd(IntPtr hWnd);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr LoadKeyboardLayout(string pwszKLID, uint Flags);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT r);
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }

    // 强制关闭目标窗口中文 IME 并切换为英文半角键盘布局，防止 Alt+F -> E -> D / O 菜单加速键被中文输入法截获
    public static void EnsureEnglishIme(IntPtr hWnd) {
        try {
            IntPtr imeWnd = ImmGetDefaultIMEWnd(hWnd);
            if (imeWnd != IntPtr.Zero) {
                // WM_IME_CONTROL=0x0283; IMC_SETOPENSTATUS=0x0006 -> 0 (关闭中文输入); IMC_SETCONVERSIONMODE=0x0002 -> 0 (英文半角)
                SendMessage(imeWnd, 0x0283, (IntPtr)0x0006, IntPtr.Zero);
                SendMessage(imeWnd, 0x0283, (IntPtr)0x0002, IntPtr.Zero);
            }
            IntPtr hkl = LoadKeyboardLayout("00000409", 0);
            if (hkl != IntPtr.Zero) {
                PostMessage(hWnd, 0x0050, IntPtr.Zero, hkl); // WM_INPUTLANGCHANGEREQUEST -> en-US
            }
        } catch {}
    }

    public static bool ForceForeground(IntPtr hWnd, bool maximize) {
        uint targetPid; uint targetTid = GetWindowThreadProcessId(hWnd, out targetPid);
        for (int attempt = 0; attempt < 4; attempt++) {
            IntPtr fg = GetForegroundWindow();
            uint p1, myTid = GetCurrentThreadId();
            uint fgTid = GetWindowThreadProcessId(fg, out p1);
            // 发送无害 Alt 键解除 Windows 前台焦点锁
            keybd_event(0x12, 0, 0, UIntPtr.Zero);
            keybd_event(0x12, 0, 2, UIntPtr.Zero);
            if (fgTid != myTid) AttachThreadInput(fgTid, myTid, true);
            if (targetTid != myTid) AttachThreadInput(targetTid, myTid, true);
            if (maximize) ShowWindow(hWnd, 3);
            else ShowWindow(hWnd, 9);
            BringWindowToTop(hWnd);
            SetForegroundWindow(hWnd);
            if (fgTid != myTid) AttachThreadInput(fgTid, myTid, false);
            if (targetTid != myTid) AttachThreadInput(targetTid, myTid, false);
            System.Threading.Thread.Sleep(350);
            IntPtr curFg = GetForegroundWindow();
            uint curPid; GetWindowThreadProcessId(curFg, out curPid);
            if (curFg == hWnd || curPid == targetPid) {
                EnsureEnglishIme(hWnd);
                return true;
            }
        }
        IntPtr lastFg = GetForegroundWindow();
        uint lastPid; GetWindowThreadProcessId(lastFg, out lastPid);
        if (lastFg == hWnd || lastPid == targetPid) {
            EnsureEnglishIme(hWnd);
            return true;
        }
        return false;
    }

    public static void Click(int x, int y) {
        SetCursorPos(x, y);
        System.Threading.Thread.Sleep(80);
        mouse_event(0x0002, 0, 0, 0, UIntPtr.Zero);
        System.Threading.Thread.Sleep(50);
        mouse_event(0x0004, 0, 0, 0, UIntPtr.Zero);
    }

    public static void AltKey(byte vk) {
        keybd_event(0x12, 0, 0, UIntPtr.Zero);
        System.Threading.Thread.Sleep(40);
        keybd_event(vk, 0, 0, UIntPtr.Zero);
        System.Threading.Thread.Sleep(40);
        keybd_event(vk, 0, 2, UIntPtr.Zero);
        System.Threading.Thread.Sleep(40);
        keybd_event(0x12, 0, 2, UIntPtr.Zero);
    }

    public static void Key(byte vk) {
        keybd_event(vk, 0, 0, UIntPtr.Zero);
        System.Threading.Thread.Sleep(40);
        keybd_event(vk, 0, 2, UIntPtr.Zero);
    }

    public static List<IntPtr> ListProcWindows(uint targetPid) {
        var res = new List<IntPtr>();
        EnumWindows((h, l) => {
            if (!IsWindowVisible(h)) return true;
            uint pid; GetWindowThreadProcessId(h, out pid);
            if (pid == targetPid) res.Add(h);
            return true;
        }, IntPtr.Zero);
        return res;
    }

    public static string GetTitle(IntPtr h) {
        var sb = new StringBuilder(512); GetWindowText(h, sb, 512); return sb.ToString();
    }

    public static string GetClass(IntPtr h) {
        var sb = new StringBuilder(256); GetClassName(h, sb, 256); return sb.ToString();
    }

    public static List<IntPtr> FindChildByClass(IntPtr parent, string cls) {
        var res = new List<IntPtr>();
        EnumChildWindows(parent, (h, l) => {
            if (GetClass(h) == cls) res.Add(h);
            return true;
        }, IntPtr.Zero);
        return res;
    }
}
"@

function Find-DfmMainWindow {
    $procs = Get-Process -Name "dfmapp_submodule" -ErrorAction SilentlyContinue
    foreach ($p in $procs) {
        foreach ($h in [JlcDfmWin]::ListProcWindows([uint32]$p.Id)) {
            $cls = [JlcDfmWin]::GetClass($h)
            $title = [JlcDfmWin]::GetTitle($h)
            if ($cls -like "Qt*QWindow*" -and $title -and $title -ne "dfmapp_submodule" -and $title -ne "提示") {
                return @{ Hwnd = $h; Pid = [uint32]$p.Id; Title = $title }
            }
        }
        $best = $null; $bestArea = 0
        foreach ($h in [JlcDfmWin]::ListProcWindows([uint32]$p.Id)) {
            $cls = [JlcDfmWin]::GetClass($h)
            if ($cls -like "Qt*QWindow*") {
                $r = New-Object JlcDfmWin+RECT
                [JlcDfmWin]::GetWindowRect($h, [ref]$r) | Out-Null
                $area = ($r.R - $r.L) * ($r.B - $r.T)
                if ($area -gt $bestArea -and ($r.R - $r.L) -ge 800) {
                    $bestArea = $area; $best = $h
                }
            }
        }
        if ($best) { return @{ Hwnd = $best; Pid = [uint32]$p.Id; Title = [JlcDfmWin]::GetTitle($best) } }
    }
    return $null
}

$win = Find-DfmMainWindow
if ($null -eq $win) {
    if (-not $DfmExe) {
        $candidates = @(
            $env:JLC_DFM_EXE,
            "D:\Apps\jlc-dfm\dfmapp.exe",
            "C:\Program Files\jlc-dfm\dfmapp.exe",
            "C:\Program Files (x86)\jlc-dfm\dfmapp.exe"
        ) | Where-Object { $_ -and (Test-Path $_) }
        if ($candidates) { $DfmExe = $candidates[0] }
    }
    if (-not $DfmExe -or -not (Test-Path $DfmExe)) {
        Write-Error "BLOCKED: 未检测到运行中的嘉立创 DFM 客户端，且未找到 dfmapp.exe（请先启动嘉立创 DFM 或传入 --dfm-exe / 设置 JLC_DFM_EXE）"
        exit 2
    }
    Start-Process -FilePath $DfmExe
    $waitStart = Get-Date
    while ($null -eq $win -and ((Get-Date) - $waitStart).TotalSeconds -lt 30) {
        Start-Sleep -Milliseconds 1000
        $win = Find-DfmMainWindow
    }
    if ($null -eq $win) {
        Write-Error "BLOCKED: 启动 dfmapp.exe 后 30 秒内未检测到 DFM 主窗口"
        exit 2
    }
}

$mainHwnd = $win.Hwnd
$dfmPid = $win.Pid
Write-Output "INFO: 锁定嘉立创 DFM 窗口 HWND=$mainHwnd PID=$dfmPid Title='$($win.Title)'"

if (-not [JlcDfmWin]::ForceForeground($mainHwnd, $true)) {
    Write-Error "BLOCKED: 无法将嘉立创 DFM 窗口置顶"
    exit 2
}
Start-Sleep -Milliseconds 400
[JlcDfmWin]::Key(0x1B) # Esc 清空可能残留的 Qt 菜单焦点
Start-Sleep -Milliseconds 250
$root = [System.Windows.Automation.AutomationElement]::FromHandle($mainHwnd)
$openBtn = $root.FindFirst(
    [System.Windows.Automation.TreeScope]::Descendants,
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, "打开(O)"))
)
if ($null -ne $openBtn) {
    $r = $openBtn.Current.BoundingRectangle
    if ($r.Width -gt 0 -and $r.Height -gt 0) {
        [JlcDfmWin]::Click([int]($r.Left + $r.Width / 2), [int]($r.Top + $r.Height / 2))
    } else {
        [JlcDfmWin]::AltKey(0x46); Start-Sleep -Milliseconds 400; [JlcDfmWin]::Key(0x4F)
    }
} else {
    # 回退使用菜单快捷键 Alt+F -> O 打开文件（兼容 UIA 树延迟或工具栏折叠）
    [JlcDfmWin]::AltKey(0x46) # F
    Start-Sleep -Milliseconds 400
    [JlcDfmWin]::Key(0x4F)    # O
}

$dlgHwnd = [IntPtr]::Zero
$t0 = Get-Date
$retriedOpenKey = $false
while (((Get-Date) - $t0).TotalSeconds -lt 15) {
    Start-Sleep -Milliseconds 300
    foreach ($h in [JlcDfmWin]::ListProcWindows($dfmPid)) {
        if ([JlcDfmWin]::GetClass($h) -eq "#32770") { $dlgHwnd = $h; break }
    }
    if ($dlgHwnd -ne [IntPtr]::Zero) { break }
    if (-not $retriedOpenKey -and ((Get-Date) - $t0).TotalSeconds -ge 6) {
        $retriedOpenKey = $true
        [JlcDfmWin]::ForceForeground($mainHwnd, $true) | Out-Null
        Start-Sleep -Milliseconds 250
        [JlcDfmWin]::Key(0x1B); Start-Sleep -Milliseconds 200
        [JlcDfmWin]::AltKey(0x46); Start-Sleep -Milliseconds 450; [JlcDfmWin]::Key(0x4F)
    }
}
if ($dlgHwnd -eq [IntPtr]::Zero) {
    Write-Error "BLOCKED: 点击「打开(O)」后未弹出文件选择框"
    exit 2
}

$cbEx = [JlcDfmWin]::FindWindowEx($dlgHwnd, [IntPtr]::Zero, "ComboBoxEx32", $null)
$cb = [JlcDfmWin]::FindWindowEx($cbEx, [IntPtr]::Zero, "ComboBox", $null)
$edit = [JlcDfmWin]::FindWindowEx($cb, [IntPtr]::Zero, "Edit", $null)
$dlgOpenBtn = [JlcDfmWin]::FindWindowEx($dlgHwnd, [IntPtr]::Zero, "Button", "打开(&O)")
if ($edit -eq [IntPtr]::Zero -or $dlgOpenBtn -eq [IntPtr]::Zero) {
    Write-Error "BLOCKED: 无法定位文件选择框内的路径输入框或打开按钮"
    exit 2
}
[JlcDfmWin]::SendMessage($edit, 0x000C, [IntPtr]::Zero, $GerberZip) | Out-Null
Start-Sleep -Milliseconds 300
$br = New-Object JlcDfmWin+RECT
[JlcDfmWin]::GetWindowRect($dlgOpenBtn, [ref]$br) | Out-Null
[JlcDfmWin]::SetForegroundWindow($dlgHwnd) | Out-Null
Start-Sleep -Milliseconds 150
[JlcDfmWin]::Click([int](($br.L + $br.R) / 2), [int](($br.T + $br.B) / 2))

$zipName = [System.IO.Path]::GetFileName($GerberZip)
$t0 = Get-Date
$loaded = $false
while (((Get-Date) - $t0).TotalSeconds -lt 60) {
    Start-Sleep -Milliseconds 1000
    $curTitle = [JlcDfmWin]::GetTitle($mainHwnd)
    $subWins = [JlcDfmWin]::ListProcWindows($dfmPid) | Where-Object { $_ -ne $mainHwnd }
    if ($curTitle -like "*$zipName*" -and $subWins.Count -eq 0) {
        $loaded = $true
        break
    }
}
if (-not $loaded) {
    Write-Error "BLOCKED: 等待加载 $zipName 超时（当前标题：$([JlcDfmWin]::GetTitle($mainHwnd))）"
    exit 2
}
Write-Output "INFO: 已导入 $zipName"
Start-Sleep -Milliseconds 1500

$analysisRan = $false
for ($runTry = 0; $runTry -lt 2 -and -not $analysisRan; $runTry++) {
    if (-not [JlcDfmWin]::ForceForeground($mainHwnd, $true)) {
        Write-Error "BLOCKED: 无法置顶 DFM 主窗口以执行 PCB 检查"
        exit 2
    }
    Start-Sleep -Milliseconds 400
    $root = [System.Windows.Automation.AutomationElement]::FromHandle($mainHwnd)
    $runBtn = $root.FindFirst(
        [System.Windows.Automation.TreeScope]::Descendants,
        (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, "执行PCB检查"))
    )
    if ($null -eq $runBtn) {
        Write-Error "BLOCKED: 未找到「执行PCB检查」按钮"
        exit 2
    }
    $rr = $runBtn.Current.BoundingRectangle
    [JlcDfmWin]::Click([int]($rr.Left + $rr.Width / 2), [int]($rr.Top + $rr.Height / 2))

    $progHwnd = [IntPtr]::Zero
    $t0 = Get-Date
    while (((Get-Date) - $t0).TotalSeconds -lt 15) {
        Start-Sleep -Milliseconds 500
        foreach ($h in [JlcDfmWin]::ListProcWindows($dfmPid)) {
            if ($h -ne $mainHwnd -and [JlcDfmWin]::GetTitle($h) -eq "dfmapp_submodule") {
                $progHwnd = $h; break
            }
        }
        if ($progHwnd -ne [IntPtr]::Zero) { break }
    }
    if ($progHwnd -ne [IntPtr]::Zero) {
        $pStart = Get-Date
        Write-Output "INFO: PCB DFM 全量分析进行中 (HWND=$progHwnd)..."
        while (((Get-Date) - $pStart).TotalSeconds -lt $TimeoutSec) {
            if (-not ([JlcDfmWin]::IsWindow($progHwnd) -and [JlcDfmWin]::IsWindowVisible($progHwnd))) {
                break
            }
            Start-Sleep -Seconds 3
        }
        if ([JlcDfmWin]::IsWindow($progHwnd) -and [JlcDfmWin]::IsWindowVisible($progHwnd)) {
            Write-Error "BLOCKED: PCB DFM 分析超过 ${TimeoutSec}s 未完成"
            exit 2
        }
        $elapsed = ((Get-Date) - $pStart).TotalSeconds
        if ($elapsed -ge 3 -or $runTry -ge 1) {
            $analysisRan = $true
        } else {
            Write-Output "INFO: 分析弹窗瞬时退出（$([math]::Round($elapsed,1))s），等待 2 秒后重试点击「执行PCB检查」..."
            Start-Sleep -Seconds 2
        }
    } else {
        if ($runTry -ge 1) {
            Start-Sleep -Seconds 5
            $analysisRan = $true
        } else {
            Write-Output "INFO: 未检测到分析进度弹窗，等待 2 秒后重试点击「执行PCB检查」..."
            Start-Sleep -Seconds 2
        }
    }
}
Start-Sleep -Seconds 2
Write-Output "INFO: PCB DFM 分析完成"

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$dfmZipPath = Join-Path $OutDir "dfm.zip"
if (Test-Path $dfmZipPath) { Remove-Item -Force $dfmZipPath -ErrorAction SilentlyContinue }

$folderDlg = [IntPtr]::Zero
for ($tryExport = 0; $tryExport -lt 3 -and $folderDlg -eq [IntPtr]::Zero; $tryExport++) {
    # 每次重试都重新置顶并清理可能残留的弹窗或菜单焦点
    foreach ($h in [JlcDfmWin]::ListProcWindows($dfmPid)) {
        if ($h -ne $mainHwnd -and [JlcDfmWin]::GetTitle($h) -eq "提示") {
            [JlcDfmWin]::PostMessage($h, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero) | Out-Null
        }
    }
    if (-not [JlcDfmWin]::ForceForeground($mainHwnd, $true)) {
        Write-Error "BLOCKED: 无法置顶 DFM 主窗口以导出 DFM 数据"
        exit 2
    }
    Start-Sleep -Milliseconds 300
    [JlcDfmWin]::EnsureEnglishIme($mainHwnd)
    [JlcDfmWin]::Key(0x1B)    # Esc
    Start-Sleep -Milliseconds 250
    $fileMenu = $null
    try {
        $rootEx = [System.Windows.Automation.AutomationElement]::FromHandle($mainHwnd)
        $fileMenu = $rootEx.FindFirst(
            [System.Windows.Automation.TreeScope]::Descendants,
            (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, "文件(F)"))
        )
    } catch {}
    if ($null -ne $fileMenu) {
        $fr = $fileMenu.Current.BoundingRectangle
        if ($fr.Width -gt 0 -and $fr.Height -gt 0) {
            [JlcDfmWin]::Click([int]($fr.Left + $fr.Width / 2), [int]($fr.Top + $fr.Height / 2))
        } else {
            [JlcDfmWin]::AltKey(0x46) # F
        }
    } else {
        [JlcDfmWin]::AltKey(0x46) # F
    }
    Start-Sleep -Milliseconds 500
    [JlcDfmWin]::Key(0x45)    # E
    Start-Sleep -Milliseconds 500
    [JlcDfmWin]::Key(0x44)    # D
    $t0 = Get-Date
    while (((Get-Date) - $t0).TotalSeconds -lt 8) {
        Start-Sleep -Milliseconds 300
        foreach ($h in [JlcDfmWin]::ListProcWindows($dfmPid)) {
            if ([JlcDfmWin]::GetClass($h) -eq "#32770") { $folderDlg = $h; break }
        }
        if ($folderDlg -ne [IntPtr]::Zero) { break }
    }
}
if ($folderDlg -eq [IntPtr]::Zero) {
    Write-Error "BLOCKED: 发送 文件(F) -> E -> D 后未弹出「选择文件夹」对话框（如启用了第三方中文输入法拦截字母加速键，请先切换为英文半角输入法后重试，或手动点击 文件(F) -> 导出(E) -> 导出DFM数据(D)）"
    exit 2
}

$edits = [JlcDfmWin]::FindChildByClass($folderDlg, "Edit")
$selBtn = [JlcDfmWin]::FindWindowEx($folderDlg, [IntPtr]::Zero, "Button", "选择文件夹")
if ($edits.Count -eq 0 -or $selBtn -eq [IntPtr]::Zero) {
    Write-Error "BLOCKED: 无法定位「选择文件夹」对话框的输入框或确认按钮"
    exit 2
}
# 取最底部（Top 最大）的 Edit，即「文件夹:」输入框，避开顶部搜索框
$folderEdit = $edits[0]; $maxTop = -999999
foreach ($eh in $edits) {
    $er = New-Object JlcDfmWin+RECT
    [JlcDfmWin]::GetWindowRect($eh, [ref]$er) | Out-Null
    if ($er.T -gt $maxTop -and ($er.R - $er.L) -gt 100) {
        $maxTop = $er.T; $folderEdit = $eh
    }
}
[JlcDfmWin]::SetForegroundWindow($folderDlg) | Out-Null
Start-Sleep -Milliseconds 150
[JlcDfmWin]::SendMessage($folderEdit, 0x000C, [IntPtr]::Zero, $OutDir) | Out-Null
Start-Sleep -Milliseconds 300
$sr = New-Object JlcDfmWin+RECT
[JlcDfmWin]::GetWindowRect($selBtn, [ref]$sr) | Out-Null
[JlcDfmWin]::Click([int](($sr.L + $sr.R) / 2), [int](($sr.T + $sr.B) / 2))

$t0 = Get-Date
$exported = $false
while (((Get-Date) - $t0).TotalSeconds -lt 60) {
    Start-Sleep -Milliseconds 1000
    if (Test-Path $dfmZipPath) {
        $s1 = (Get-Item $dfmZipPath).Length
        Start-Sleep -Milliseconds 600
        $s2 = (Get-Item $dfmZipPath).Length
        if ($s1 -gt 0 -and $s1 -eq $s2) {
            $exported = $true
            break
        }
    }
}
foreach ($h in [JlcDfmWin]::ListProcWindows($dfmPid)) {
    if ([JlcDfmWin]::GetTitle($h) -eq "提示") {
        [JlcDfmWin]::PostMessage($h, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero) | Out-Null
    }
}
if (-not $exported) {
    Write-Error "BLOCKED: 等待 dfm.zip 导出至 $OutDir 超时"
    exit 2
}
Write-Output "INFO: 已导出 DFM 数据至 $OutDir"
'''


def _run_export_from_eda(out_dir, name):
    """调用同目录 export_gerber.py 从当前 EDA 导出 Gerber zip。"""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = Path(out_dir) / f"{name}_{ts}.zip"
    cmd = [sys.executable, str(HERE / "export_gerber.py"), "--out", str(zip_path), "--name", name]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"从 EDA 导出 Gerber 失败：{proc.stderr.strip() or proc.stdout.strip()}")
    if proc.stdout.strip():
        print(proc.stdout.strip())
    return zip_path


def cmd_run(a):
    if platform.system() != "Windows":
        print("BLOCKED: 嘉立创 DFM 客户端自动化仅支持 Windows 桌面环境；非 Windows 环境请先在 DFM 导出 dfm.zip 后使用 parse 子命令，或降级使用 gerber_guard.py。", file=sys.stderr)
        return 2

    out_dir = Path(a.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    if a.from_eda:
        try:
            gerber_zip = _run_export_from_eda(out_dir, a.name)
        except Exception as e:
            print(f"BLOCKED: {e}", file=sys.stderr)
            return 2
    else:
        if not a.gerber:
            print("BLOCKED: 请提供 --gerber <zip路径> 或指定 --from-eda", file=sys.stderr)
            return 2
        gerber_zip = Path(a.gerber).resolve()
        if not gerber_zip.is_file():
            print(f"BLOCKED: Gerber 文件不存在：{gerber_zip}", file=sys.stderr)
            return 2

    dfm_out_dir = out_dir / "dfm-result"
    dfm_out_dir.mkdir(parents=True, exist_ok=True)

    dfm_zip = dfm_out_dir / "dfm.zip"
    for attempt in range(2):
        with tempfile.NamedTemporaryFile("w", suffix=".ps1", encoding="utf-8-sig", delete=False) as tf:
            tf.write(PS_AUTOMATION_SCRIPT)
            ps_path = Path(tf.name)

        try:
            cmd = [
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", str(ps_path),
                "-GerberZip", str(gerber_zip),
                "-OutDir", str(dfm_out_dir),
                "-TimeoutSec", str(a.timeout),
            ]
            if a.dfm_exe:
                cmd.extend(["-DfmExe", str(Path(a.dfm_exe).resolve())])
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if proc.stdout.strip():
                print(proc.stdout.strip())
            if proc.returncode != 0:
                err_msg = proc.stderr.strip() or f"PowerShell 自动化退出码 {proc.returncode}"
                print(err_msg if err_msg.startswith("BLOCKED:") else f"BLOCKED: {err_msg}", file=sys.stderr)
                return 2
        finally:
            try:
                ps_path.unlink(missing_ok=True)
            except OSError:
                pass

        # 闭环自检：若客户端首次导入刚就绪导致「执行PCB检查」未真正触发（dfm.json 结果为空），自动重试 1 次
        if attempt == 0 and dfm_zip.is_file():
            try:
                probe_data = load_dfm_json(dfm_zip)
                has_any_res = any(bool(act.get("results")) for act in (probe_data.get("actions") or []))
                if not has_any_res:
                    print("INFO: 检测到首次导出 dfm.zip 分析结果为空（客户端导入刚就绪），自动重试一次「执行PCB检查」与导出...")
                    continue
            except Exception:
                pass
        break

    return _finish_parse(
        dfm_zip,
        a.json_out,
        a.overwrite,
        a.strict_silk,
        gerber_zip=str(gerber_zip),
        dfm_dir=str(dfm_out_dir),
        board_json=a.board_json,
        waivers_path=a.waivers,
    )


def _finish_parse(dfm_path, json_out, overwrite, strict_silk, gerber_zip=None, dfm_dir=None, board_json=None, waivers_path=None):
    try:
        data = load_dfm_json(dfm_path)
        via_coords = extract_via_coords_from_gerber(gerber_zip)
        board_idx = _load_board_index(board_json)
        waivers = _load_waivers(waivers_path)
        rep = parse_dfm_data(
            data,
            include_silk_as_block=strict_silk,
            via_coords_mil=via_coords,
            board_idx=board_idx,
            waivers=waivers,
        )
    except Exception as e:
        print(f"BLOCKED: 解析 DFM 结果失败：{e}", file=sys.stderr)
        return 2

    if gerber_zip:
        rep["gerber_zip"] = str(Path(gerber_zip).resolve())
    if dfm_dir:
        rep["dfm_result_dir"] = dfm_dir
    rep["dfm_source"] = str(Path(dfm_path).resolve())

    if json_out:
        out_p = Path(json_out)
        if out_p.exists() and not overwrite:
            print(f"BLOCKED: 输出文件已存在，拒绝覆盖：{out_p}（如需覆盖请传 --overwrite）", file=sys.stderr)
            return 2
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")

    print(render_report(rep))
    return 1 if rep["overall"] == "BLOCK" else 0


def _layer_name_to_num(layer_name):
    """将 Gerber 层文件名映射为嘉立创 EDA 层号（1=Top, 2=Bottom；未知返回 None）。"""
    s = str(layer_name or "").lower()
    if any(k in s for k in ("toplayer", "topsolder", "topsilk")) or s.endswith((".gtl", ".gts", ".gto")):
        return 1
    if any(k in s for k in ("bottomlayer", "bottomsolder", "bottomsilk")) or s.endswith((".gbl", ".gbs", ".gbo")):
        return 2
    m = re.search(r"\.g(\d+)l$", s)
    if m:
        return int(m.group(1))
    return None


def _parse_dfm_pad_size_mil(name):
    """从 DFM 焊盘几何名（如 rect245.276x375.591 / oval55x25 / s100 / r24）解析近似宽高（mil）。"""
    s = str(name or "").strip().lower()
    m = re.match(r"^(?:rect|oval)([\d.]+)x([\d.]+)$", s)
    if m:
        return float(m.group(1)), float(m.group(2))
    m = re.match(r"^[sr]([\d.]+)$", s)
    if m:
        v = float(m.group(1))
        return v, v
    return 0, 0


def _classify_via_in_pad(ex, ey, layer_num, name1, name2, board_idx, layers_count=None):
    """区分大面积散热/接地焊盘(EPAD)过孔与普通贴片/细脚高危盘中孔。"""
    near_via = None
    best_vd2 = 400
    for vx, vy, vid, vnet, vlock, vh, vo in board_idx["vias"]:
        d2 = (ex - vx) ** 2 + (ey - vy) ** 2
        if d2 < best_vd2:
            best_vd2 = d2
            near_via = {
                "via_id": vid,
                "net": vnet,
                "locked": vlock,
                "hole_mil": round(vh, 2),
                "outer_mil": round(vo, 2),
                "dist_mil": round(math.sqrt(d2), 2),
                "coord_mil": [round(vx, 2), round(vy, 2)],
            }

    # 先查是否落入某个焊盘包络内（同网络优先，其次大 EPAD），再退回最近焊盘
    via_net = near_via["net"] if near_via else ""
    hit_pad = None
    hit_key = (-1, -1)
    nearest_pad = None
    best_pd2 = 1600
    for pad in board_idx["pads"]:
        if not pad["is_th"] and layer_num is not None and pad["layer"] is not None and int(pad["layer"]) != layer_num:
            continue
        pw, ph = pad["w"], pad["h"]
        d2 = (ex - pad["x"]) ** 2 + (ey - pad["y"]) ** 2
        net_match = 1 if (via_net and pad["net"] == via_net) else 0
        if d2 < best_pd2 and (nearest_pad is None or net_match >= (1 if (via_net and nearest_pad["net"] == via_net) else 0)):
            best_pd2 = d2
            nearest_pad = pad
        half_span = max(pw, ph) / 2 + 6
        if half_span > 6 and abs(ex - pad["x"]) <= half_span and abs(ey - pad["y"]) <= half_span:
            key = (net_match, pw * ph)
            if key > hit_key:
                hit_key = key
                hit_pad = pad

    pad_obj = hit_pad or nearest_pad
    pw = pad_obj["w"] if pad_obj else 0
    ph = pad_obj["h"] if pad_obj else 0
    # 分别按 (短边, 长边) 归一化后再用 DFM name2 兜底，避免旋转 90° 焊盘宽高校验交叉放大
    p_short, p_long = (min(pw, ph), max(pw, ph)) if (pw > 0 and ph > 0) else (0, max(pw, ph))
    dfm_w, dfm_h = _parse_dfm_pad_size_mil(name2)
    d_short, d_long = (min(dfm_w, dfm_h), max(dfm_w, dfm_h)) if (dfm_w > 0 and dfm_h > 0) else (0, max(dfm_w, dfm_h))
    short_side = max(p_short, d_short)
    long_side = max(p_long, d_long)
    eff_w, eff_h = long_side, short_side

    via_hole = near_via["hole_mil"] if near_via and near_via["hole_mil"] > 0 else 0
    if via_hole <= 0:
        d1w, _ = _parse_dfm_pad_size_mil(name1)
        via_hole = d1w

    pad_info = None
    if pad_obj:
        pad_info = {
            "pad_id": pad_obj["id"],
            "net": pad_obj["net"],
            "designator": pad_obj["designator"],
            "size_mil": [round(pad_obj["w"], 1), round(pad_obj["h"], 1)],
            "coord_mil": [round(pad_obj["x"], 2), round(pad_obj["y"], 2)],
        }

    is_low_layer = (layers_count is None) or (int(layers_count) <= 4)
    is_small_qfn_epad = False
    if pad_obj and short_side >= 50 and long_side >= 50:
        pnet_u = str(pad_obj.get("net") or via_net or "").upper()
        if pnet_u == "GND" or "GND" in pnet_u:
            px0, py0 = pad_obj["x"], pad_obj["y"]
            at_comp_center = any(
                (px0 - cx) ** 2 + (py0 - cy) ** 2 <= 144
                for cx, cy, _des in (board_idx.get("comps") or [])
            )
            ring_pads = sum(
                1 for op in board_idx["pads"]
                if op["id"] != pad_obj["id"]
                and (op["x"] - px0) ** 2 + (op["y"] - py0) ** 2 <= 14400
                and max(op["w"], op["h"]) <= 45
            )
            if at_comp_center and ring_pads >= 8:
                is_small_qfn_epad = True
    if (short_side >= 60 and long_side >= 80) or is_small_qfn_epad:
        return {
            "diagnosis": "EPAD_THERMAL_VIA",
            "via": near_via,
            "pad": pad_info,
            "eff_pad_size_mil": [round(eff_w, 1), round(eff_h, 1)],
            "hint": "合法大面积散热/接地焊盘(EPAD)过孔阵：严禁盲删；保持钢网分格开窗控制下锡量，可登记至 --waivers 豁免",
        }
    if short_side > 0 and (short_side < 15 or (via_hole > 0 and via_hole >= short_side)):
        vid_s = near_via["via_id"] if near_via else "?"
        return {
            "diagnosis": "FINE_PITCH_PAD_PIERCED",
            "via": near_via,
            "pad": pad_info,
            "eff_pad_size_mil": [round(eff_w, 1), round(eff_h, 1)],
            "hint": f"极高危：过孔({vid_s} 孔径≈{round(via_hole,1)}mil)直接打穿细脚焊盘(宽≈{round(short_side,1)}mil)，必发虚焊/打烂焊盘/连锡，请立即移出焊盘扇出",
        }
    if short_side > 0:
        vid_s = near_via["via_id"] if near_via else "?"
        layer_s = f"{layers_count}层常规板" if layers_count else "常规板"
        if is_low_layer:
            return {
                "diagnosis": "NORMAL_SMD_VIA_IN_PAD",
                "via": near_via,
                "pad": pad_info,
                "eff_pad_size_mil": [round(eff_w, 1), round(eff_h, 1)],
                "hint": f"高危（{layer_s}过孔盖油）：普通小贴片焊盘({round(eff_w,1)}x{round(eff_h,1)}mil)打盘中孔({vid_s})易回流吸锡导致立碑/虚焊，强烈建议将过孔拉出焊盘外侧 10~15mil 扇出",
            }
        return {
            "diagnosis": "VIA_IN_PAD_HIGH_LAYER",
            "via": near_via,
            "pad": pad_info,
            "eff_pad_size_mil": [round(eff_w, 1), round(eff_h, 1)],
            "hint": f"多层板盘中孔({vid_s})：若确认下单树脂塞孔+电镀填平工艺可豁免，否则请移出普通贴片焊盘",
        }
    return {
        "diagnosis": "VIA_IN_PAD_REVIEW",
        "via": near_via,
        "pad": pad_info,
        "eff_pad_size_mil": [round(eff_w, 1), round(eff_h, 1)],
        "hint": "未能确定焊盘尺寸，请核实是否为大面积散热盘(EPAD)或普通贴片焊盘",
    }


def _pt_rot_rect_dist(cx, cy, px, py, w, h, rot_deg=0):
    """计算点 (cx, cy) 到中心在 (px, py)、宽高 (w, h)、旋转 rot_deg 度的矩形的精确欧氏距离（矩形内返回 0）。"""
    hw = w / 2 if w > 0 else 15
    hh = h / 2 if h > 0 else 15
    dx, dy = cx - px, cy - py
    if rot_deg:
        rad = math.radians(-rot_deg)
        ca, sa = math.cos(rad), math.sin(rad)
        lx = dx * ca - dy * sa
        ly = dx * sa + dy * ca
    else:
        lx, ly = dx, dy
    ox = max(abs(lx) - hw, 0)
    oy = max(abs(ly) - hh, 0)
    return math.hypot(ox, oy)


def _seg_seg_dist(ax1, ay1, ax2, ay2, bx1, by1, bx2, by2):
    """计算 2D 线段 A 与 B 的精确欧氏距离（相交/共线重叠返回 0）。"""
    def _ccw(px, py, qx, qy, rx, ry):
        return (qx - px) * (ry - py) - (qy - py) * (rx - px)

    d1 = _ccw(ax1, ay1, ax2, ay2, bx1, by1)
    d2 = _ccw(ax1, ay1, ax2, ay2, bx2, by2)
    d3 = _ccw(bx1, by1, bx2, by2, ax1, ay1)
    d4 = _ccw(bx1, by1, bx2, by2, ax2, ay2)
    if ((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0)) and ((d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0)):
        return 0
    return math.sqrt(min(
        _pt_seg_dist2(ax1, ay1, bx1, by1, bx2, by2),
        _pt_seg_dist2(ax2, ay2, bx1, by1, bx2, by2),
        _pt_seg_dist2(bx1, by1, ax1, ay1, ax2, ay2),
        _pt_seg_dist2(bx2, by2, ax1, ay1, ax2, ay2),
    ))


def _suggest_via_relocation(
    vx, vy, via_net, via_id, via_outer_mil, board_idx,
    search_rad_mil=45, step_mil=5, min_move_mil=12, pad_clear_mil=6,
):
    """纯标准库局部避障快筛：寻找盘中孔/擦边过孔就近安全落脚坐标（精确旋转矩形焊盘距离 >=pad_clear_mil，全层异网 >=7mil，且同层连线不跨异网墙）。"""
    vr = max(via_outer_mil / 2, 10)
    pre_rad = search_rad_mil + 40
    pre_r2 = pre_rad * pre_rad

    # 识别该过孔实际有连接的层（连线层 + 所在焊盘层），用于防止推荐点被同层异网线墙隔断
    active_layers = set()
    for x1, y1, x2, y2, _tid, tnet, tlyr, _tw in board_idx["tracks"]:
        if tnet == via_net and tlyr is not None and _pt_seg_dist2(vx, vy, x1, y1, x2, y2) <= 225:
            active_layers.add(int(tlyr))
    for pad in board_idx["pads"]:
        if pad["net"] == via_net and pad["layer"] is not None:
            if _pt_rot_rect_dist(vx, vy, pad["x"], pad["y"], pad["w"], pad["h"], pad.get("rotation", 0)) <= 12:
                if int(pad["layer"]) in (1, 2):
                    active_layers.add(int(pad["layer"]))
    if not active_layers:
        active_layers = {1}

    local_pads = []
    for pad in board_idx["pads"]:
        dx, dy = pad["x"] - vx, pad["y"] - vy
        if dx * dx + dy * dy <= pre_r2:
            local_pads.append((pad["x"], pad["y"], pad["w"], pad["h"], pad.get("rotation", 0), pad["id"], pad["net"]))

    local_vias = []
    for ox, oy, oid, onet, _ol, _oh, oo in board_idx["vias"]:
        if oid == via_id:
            continue
        dx, dy = ox - vx, oy - vy
        if dx * dx + dy * dy <= pre_r2:
            local_vias.append((ox, oy, max(oo / 2, 10), oid, onet))

    local_tracks = []
    for x1, y1, x2, y2, tid, tnet, tlyr, tw in board_idx["tracks"]:
        if tnet == via_net:
            continue
        if _pt_seg_dist2(vx, vy, x1, y1, x2, y2) <= pre_r2:
            local_tracks.append((x1, y1, x2, y2, tw / 2, tid, tnet, int(tlyr) if tlyr is not None else None))

    feasible = []
    best_infeasible = (-9999, None, "")
    steps = range(-search_rad_mil, search_rad_mil + 1, step_mil)
    for dx in steps:
        for dy in steps:
            if dx == 0 and dy == 0:
                continue
            d_orig = math.hypot(dx, dy)
            if d_orig < min_move_mil or d_orig > search_rad_mil:
                continue
            cx, cy = vx + dx, vy + dy
            min_margin = 9999
            blocker = ""
            # 1) 距所有焊盘精确旋转矩形外缘 >= pad_clear_mil（兼顾矩形角点防撞与长条焊盘短轴空间）
            for px, py, pw, ph, prot, pid, pnet in local_pads:
                m = _pt_rot_rect_dist(cx, cy, px, py, pw, ph, prot) - vr - pad_clear_mil
                if m < min_margin:
                    min_margin = m
                    blocker = f"pad={pid}({pnet})"
            # 2) 距其他过孔外缘 >= 7mil，且原孔→新孔直连通道不穿异网过孔
            for ox, oy, orad, oid, onet in local_vias:
                m = math.hypot(cx - ox, cy - oy) - orad - vr - 7
                if m < min_margin:
                    min_margin = m
                    blocker = f"via={oid}({onet})"
                if onet != via_net:
                    mc = math.sqrt(_pt_seg_dist2(ox, oy, vx, vy, cx, cy)) - orad - 7
                    if mc < min_margin:
                        min_margin = mc
                        blocker = f"path_via={oid}({onet})"
            # 3) 距顶/底层所有异网走线外缘 >= 7mil
            # 4) 在该过孔有连接的层上，原孔→新孔通道不得跨越/硬擦同层异网走线（按 6mil 扇出线 + 4mil 净空）
            for x1, y1, x2, y2, tw2, tid, tnet, tlyr in local_tracks:
                m = math.sqrt(_pt_seg_dist2(cx, cy, x1, y1, x2, y2)) - tw2 - vr - 7
                if m < min_margin:
                    min_margin = m
                    blocker = f"line={tid}({tnet})"
                if tlyr in active_layers:
                    mc = _seg_seg_dist(vx, vy, cx, cy, x1, y1, x2, y2) - tw2 - 7
                    if mc < min_margin:
                        min_margin = mc
                        blocker = f"cross_L{tlyr}={tid}({tnet})"
            if min_margin >= 0:
                feasible.append((round(d_orig, 1), -round(min_margin, 2), round(cx, 2), round(cy, 2), round(min_margin, 2)))
            elif min_margin > best_infeasible[0]:
                best_infeasible = (round(min_margin, 2), [round(cx, 2), round(cy, 2)], blocker)

    if feasible:
        feasible.sort()
        top = [{"coord_mil": [f[2], f[3]], "dist_mil": f[0], "min_margin_mil": f[4]} for f in feasible[:3]]
        return {"feasible": True, "best": top[0], "candidates": top, "pad_clear_mil": pad_clear_mil}
    return {
        "feasible": False,
        "max_margin_mil": best_infeasible[0],
        "best_try_coord_mil": best_infeasible[1],
        "primary_blocker": best_infeasible[2],
        "pad_clear_mil": pad_clear_mil,
    }


def _diagnose_pad_to_pad(ex, ey, layer_num, name1, name2, val_mil, board_idx):
    """区分 pad2pad 中的「同网贴片焊盘紧贴过孔外环狭缝」与「真实焊盘间过近」，并给出外挪推荐坐标。"""
    near_v = []
    for vx, vy, vid, vnet, vlock, vh, vo in board_idx["vias"]:
        d = math.hypot(vx - ex, vy - ey)
        if d <= 25:
            near_v.append((d, vid, vnet, vlock, vh, vo, vx, vy))
    near_v.sort(key=lambda x: x[0])

    near_p = []
    for pad in board_idx["pads"]:
        if not pad["is_th"] and layer_num is not None and pad["layer"] is not None and int(pad["layer"]) != layer_num:
            continue
        d = _pt_rot_rect_dist(ex, ey, pad["x"], pad["y"], pad["w"], pad["h"], pad.get("rotation", 0))
        if d <= 20:
            near_p.append((d, pad))
    near_p.sort(key=lambda x: x[0])

    if near_v and near_p:
        vd, vid, vnet, vlock, vh, vo, vx, vy = near_v[0]
        # 优先匹配与该过孔同网络的焊盘
        same_pad = next((p for _d, p in near_p if vnet and p["net"] == vnet), None)
        if same_pad is not None:
            via_info = {
                "via_id": vid,
                "net": vnet,
                "locked": vlock,
                "hole_mil": round(vh, 2),
                "outer_mil": round(vo, 2),
                "dist_mil": round(vd, 2),
                "coord_mil": [round(vx, 2), round(vy, 2)],
            }
            pad_info = {
                "pad_id": same_pad["id"],
                "net": same_pad["net"],
                "designator": same_pad["designator"],
                "size_mil": [round(same_pad["w"], 1), round(same_pad["h"], 1)],
                "coord_mil": [round(same_pad["x"], 2), round(same_pad["y"], 2)],
            }
            # 优先用 6mil 焊盘净空找最优小步外挪点；无解时降一档试 5mil（仍稳稳脱离 <4mil RED 红线）
            reloc = _suggest_via_relocation(
                vx, vy, vnet, vid, vo, board_idx,
                search_rad_mil=36, step_mil=2, min_move_mil=4, pad_clear_mil=6,
            )
            if not reloc["feasible"]:
                reloc_5 = _suggest_via_relocation(
                    vx, vy, vnet, vid, vo, board_idx,
                    search_rad_mil=36, step_mil=2, min_move_mil=4, pad_clear_mil=5,
                )
                if reloc_5["feasible"]:
                    reloc = reloc_5
            val_s = f"{round(val_mil, 2)}mil" if val_mil is not None else "过近"
            if reloc["feasible"]:
                bc = reloc["best"]
                pc = reloc.get("pad_clear_mil", 6)
                hint = (
                    f"同网焊盘↔过孔狭缝（pad={same_pad['id']} 紧贴同网过孔 via={vid}({vnet}) 仅 {val_s}，易形成蚀刻酸角/吸锡）："
                    f"【可小步外挪】推荐将 via={vid} 移至 EDA({bc['coord_mil'][0]},{bc['coord_mil'][1]})"
                    f"（移距 {bc['dist_mil']}mil，距焊盘 ≥{pc}mil，余量 +{bc['min_margin_mil']}mil，同层无跨异网线）"
                )
            else:
                hint = (
                    f"同网焊盘↔过孔狭缝（pad={same_pad['id']} 紧贴同网过孔 via={vid}({vnet}) 仅 {val_s}）："
                    f"【局部夹死】36mil 内无 ≥5mil 焊盘净空落点（最优余量 {reloc['max_margin_mil']}mil，主阻挡 {reloc['primary_blocker']}），单批移孔建议跳过"
                )
            return {
                "diagnosis": "SAME_NET_PAD_TO_VIA_SLIVER",
                "via": via_info,
                "pad": pad_info,
                "relocation": reloc,
                "hint": hint,
            }

    if len(near_p) >= 2:
        p1, p2 = near_p[0][1], near_p[1][1]
        same_n = bool(p1["net"] and p1["net"] == p2["net"])
        diag = "SAME_NET_PAD_PAIR" if same_n else "DIFF_NET_PAD_PAIR"
        hint = (
            f"命中两颗{'同网' if same_n else '异网'}焊盘 pad={p1['id']}({p1['net']}) 与 pad={p2['id']}({p2['net']})，"
            "请核对封装本身焊盘间距或检查是否存在器件重叠"
        )
        return {
            "diagnosis": diag,
            "pad": {
                "pad_id": p1["id"],
                "net": p1["net"],
                "designator": p1["designator"],
                "size_mil": [round(p1["w"], 1), round(p1["h"], 1)],
                "coord_mil": [round(p1["x"], 2), round(p1["y"], 2)],
            },
            "hint": hint,
        }
    return None


def _diagnose_hole_to_line(ex, ey, layer_num, name1, val_mil, near_tracks, board_idx):
    """定位 pth2line/npth2line 关联钻孔，计算安全外推方向与外推侧最近同层障碍物。"""
    exp_dia, _ = _parse_dfm_pad_size_mil(name1)
    best_h = None
    best_score = 999999
    for h in board_idx.get("holes") or []:
        hd = h.get("hole_mil") or 0
        if hd <= 0:
            continue
        hr = hd / 2
        d_edge = abs(math.hypot(ex - h["x"], ey - h["y"]) - hr)
        if d_edge > 40:
            continue
        dia_diff = abs(hd - exp_dia) if exp_dia > 0 else 0
        # 若 DFM 标注了孔径，优先孔径匹配（误差<=4mil）
        score = d_edge + (dia_diff * 5 if dia_diff > 4 else dia_diff)
        if score < best_score:
            best_score = score
            best_h = h
    if not best_h:
        return None

    hx, hy, hd = best_h["x"], best_h["y"], best_h["hole_mil"]
    hr = hd / 2
    vx, vy = ex - hx, ey - hy
    vlen = math.hypot(vx, vy)
    ux, uy = (vx / vlen, vy / vlen) if vlen > 0 else (1, 0)

    dirs = []
    if ux >= 4 / 10:
        dirs.append("向右(+X)")
    elif ux <= -4 / 10:
        dirs.append("向左(-X)")
    if uy >= 4 / 10:
        dirs.append("向上(+Y)")
    elif uy <= -4 / 10:
        dirs.append("向下(-Y)")
    dir_str = "/".join(dirs) if dirs else "沿径向远离孔心"

    cur_gap = val_mil if val_mil is not None else max(0, vlen - hr)
    need_push = max(3, int(math.ceil(10 - cur_gap)))
    hit_net = near_tracks[0]["net"] if near_tracks else ""
    hit_w = near_tracks[0]["width_mil"] if near_tracks else 6
    hit_tid = near_tracks[0]["track_id"] if near_tracks else "?"
    # 从命中走线中心线上离 (ex, ey) 最近的投影点起算外推侧净空，避免把孔到线间距误算进外推净空
    rx, ry = ex, ey
    if near_tracks:
        p1, p2 = near_tracks[0]["p1"], near_tracks[0]["p2"]
        sdx, sdy = p2[0] - p1[0], p2[1] - p1[1]
        sl2 = sdx * sdx + sdy * sdy
        st = max(0, min(1, ((ex - p1[0]) * sdx + (ey - p1[1]) * sdy) / sl2)) if sl2 > 0 else 0
        rx, ry = p1[0] + st * sdx, p1[1] + st * sdy

    # 扫描外推侧（半平面 dot > 0 且距走线参考点 <= 35mil）的同层异网障碍物
    blockers = []
    for x1, y1, x2, y2, tid, tnet, tlyr, tw in board_idx["tracks"]:
        if tnet == hit_net:
            continue
        if layer_num is not None and tlyr is not None and int(tlyr) != layer_num:
            continue
        dx, dy = x2 - x1, y2 - y1
        l2 = dx * dx + dy * dy
        t_param = max(0, min(1, ((rx - x1) * dx + (ry - y1) * dy) / l2)) if l2 > 0 else 0
        qx, qy = x1 + t_param * dx, y1 + t_param * dy
        ox, oy = qx - rx, qy - ry
        if ox * ux + oy * uy <= 0:
            continue
        dist = math.hypot(ox, oy) - tw / 2 - hit_w / 2
        if dist <= 35:
            blockers.append((round(dist, 1), f"line={tid}({tnet})"))
    for ovx, ovy, ovid, ovnet, _ol, _oh, ovo in board_idx["vias"]:
        if ovnet == hit_net:
            continue
        ox, oy = ovx - rx, ovy - ry
        if ox * ux + oy * uy <= 0:
            continue
        dist = math.hypot(ox, oy) - max(ovo / 2, 10) - hit_w / 2
        if dist <= 35:
            blockers.append((round(dist, 1), f"via={ovid}({ovnet})"))
    for pad in board_idx["pads"]:
        if pad["id"] == best_h["id"] or pad["net"] == hit_net:
            continue
        if not pad["is_th"] and layer_num is not None and pad["layer"] is not None and int(pad["layer"]) != layer_num:
            continue
        ox, oy = pad["x"] - rx, pad["y"] - ry
        if ox * ux + oy * uy <= 0:
            continue
        dist = _pt_rot_rect_dist(rx, ry, pad["x"], pad["y"], pad["w"], pad["h"], pad.get("rotation", 0)) - hit_w / 2
        if dist <= 35:
            blockers.append((round(dist, 1), f"pad={pad['id']}({pad['net']})"))
    blockers.sort(key=lambda b: b[0])

    hole_info = {
        "hole_id": best_h["id"],
        "kind": best_h["kind"],
        "net": best_h["net"],
        "coord_mil": [round(hx, 2), round(hy, 2)],
        "hole_mil": round(hd, 2),
        "plated": bool(best_h.get("plated", True)),
        "locked": bool(best_h.get("locked", False)),
    }
    hole_tag = "锁定机械孔(严禁移孔)" if hole_info["locked"] else ("非金属化孔" if not hole_info["plated"] else "通孔")
    if blockers and blockers[0][0] < need_push + 8:
        obs_str = "、".join(f"{b[1]} 净空≈{b[0]}mil" for b in blockers[:2])
        hint = (
            f"钻孔({best_h['id']} {hole_tag} 孔径≈{round(hd,1)}mil @({round(hx,1)},{round(hy,1)})) 距走线 line={hit_tid}({hit_net}) 仅 {round(cur_gap,2)}mil："
            f"请将走线{dir_str}外推 ≥{need_push}mil（使孔边净空 ≥10mil）；"
            f"【外推侧有近邻】{obs_str}，请调整拐点位置或协同微调该邻线"
        )
        diag = "HOLE_TO_LINE_PUSH_WITH_NEIGHBOR"
    else:
        near_note = f"（外推侧最近障碍 {blockers[0][1]} 净空≈{blockers[0][0]}mil，余量充足）" if blockers else "（外推侧 35mil 内无异网障碍）"
        hint = (
            f"钻孔({best_h['id']} {hole_tag} 孔径≈{round(hd,1)}mil @({round(hx,1)},{round(hy,1)})) 距走线 line={hit_tid}({hit_net}) 仅 {round(cur_gap,2)}mil："
            f"请将走线{dir_str}外推 ≥{need_push}mil（全 0°/45°/90° 绕行，使孔边净空 ≥10mil）；【外推侧空旷】{near_note}"
        )
        diag = "HOLE_TO_LINE_PUSH_CLEAR"
    return {
        "diagnosis": diag,
        "hole": hole_info,
        "push_dir": dir_str,
        "push_mil": need_push,
        "outer_blockers": [{"clearance_mil": b[0], "target": b[1]} for b in blockers[:3]],
        "hint": hint,
    }


def _seg_rot_rect_dist(sx, sy, tx, ty, px, py, w, h, rot_deg=0):
    """计算线段 (sx,sy)->(tx,ty) 到旋转矩形 (px,py,w,h,rot_deg) 的精确最小欧氏距离（相交或在矩形内返回 0）。"""
    if _pt_rot_rect_dist(sx, sy, px, py, w, h, rot_deg) == 0 or _pt_rot_rect_dist(tx, ty, px, py, w, h, rot_deg) == 0:
        return 0
    hw = w / 2 if w > 0 else 15
    hh = h / 2 if h > 0 else 15
    rad = math.radians(rot_deg) if rot_deg else 0
    ca, sa = math.cos(rad), math.sin(rad)
    corners = []
    for lx, ly in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)):
        corners.append((px + lx * ca - ly * sa, py + lx * sa + ly * ca))
    best = 999999
    for i in range(4):
        ax, ay = corners[i]
        bx, by = corners[(i + 1) % 4]
        d = _seg_seg_dist(sx, sy, tx, ty, ax, ay, bx, by)
        if d == 0:
            return 0
        if d < best:
            best = d
    return best


def _count_endpoint_connections(px, py, net, layer, self_tid, board_idx, tol_mil=3):
    """统计某走线端点 (px, py) 连接的同网络同层线段、同网络焊盘（精确旋转矩形）和同网络过孔数。"""
    t2 = tol_mil * tol_mil
    trks = 0
    for x1, y1, x2, y2, tid, tnet, tlyr, _tw in board_idx["tracks"]:
        if tid == self_tid or tnet != net:
            continue
        if layer is not None and tlyr is not None and int(tlyr) != int(layer):
            continue
        if _pt_seg_dist2(px, py, x1, y1, x2, y2) <= t2:
            trks += 1
    vias = 0
    for vx, vy, _vid, vnet, _vl, _vh, _vo in board_idx["vias"]:
        if vnet == net and (px - vx) ** 2 + (py - vy) ** 2 <= (tol_mil + 8) ** 2:
            vias += 1
    pads = 0
    for pad in board_idx["pads"]:
        if pad["net"] != net:
            continue
        if not pad["is_th"] and layer is not None and pad["layer"] is not None and int(pad["layer"]) != int(layer):
            continue
        if max(pad["w"], pad["h"]) > 0:
            if _pt_rot_rect_dist(px, py, pad["x"], pad["y"], pad["w"], pad["h"], pad.get("rotation", 0)) <= tol_mil:
                pads += 1
        elif (px - pad["x"]) ** 2 + (py - pad["y"]) ** 2 <= (tol_mil + 12) ** 2:
            pads += 1
    return {"tracks": trks, "vias": vias, "pads": pads, "total": trks + vias + pads}


def _diagnose_solder_bridge(ex, ey, layer_num, val_mil, board_idx):
    """定位阻焊桥(bridge)两侧最近两颗同层焊盘，区分密脚封装与器件间异网连锡高危并给出阻焊扩展微调建议。"""
    cands = []
    for pad in board_idx["pads"]:
        if not pad["is_th"] and layer_num is not None and pad["layer"] is not None and int(pad["layer"]) != int(layer_num):
            continue
        d = _pt_rot_rect_dist(ex, ey, pad["x"], pad["y"], pad["w"], pad["h"], pad.get("rotation", 0))
        if d <= 25:
            cands.append((d, pad))
    cands.sort(key=lambda x: x[0])
    if len(cands) < 2:
        return None
    p1, p2 = cands[0][1], cands[1][1]
    pads_out = [
        {"pad_id": p["id"], "net": p["net"], "size_mil": [round(p["w"], 1), round(p["h"], 1)], "coord_mil": [round(p["x"], 2), round(p["y"], 2)]}
        for p in (p1, p2)
    ]
    min_dim = min(min(p1["w"], p1["h"]) or 99, min(p2["w"], p2["h"]) or 99)
    diff_net = bool(p1["net"] and p2["net"] and p1["net"] != p2["net"])
    mask_key = "bottomSolderMask" if layer_num == 2 else "topSolderMask"
    val_s = f"{round(val_mil, 2)}mil" if val_mil is not None else "-"
    if min_dim <= 12 and (val_mil is None or val_mil >= 7 / 2):
        return {
            "diagnosis": "FINE_PITCH_SOLDER_BRIDGE",
            "pads": pads_out,
            "hint": (
                f"密脚封装相邻焊盘({p1['id']}/{p2['id']})阻焊桥仅 {val_s}："
                f"可将同封装细脚焊盘 {mask_key} 由 2.0mil 下调至 1.5mil（桥宽 +1.0mil 脱离 4mil 红线）；"
                f"调 pcb_PrimitivePad.modify 时须传嵌套键 {{solderMaskAndPasteMaskExpansion: {{topSolderMask, bottomSolderMask}}}}，严禁回传 -3937 锡膏哨兵值并须 get 回读验真"
            ),
        }
    if diff_net and val_mil is not None and val_mil < 7 / 2:
        return {
            "diagnosis": "DIFF_NET_BRIDGE_HIGH_RISK",
            "pads": pads_out,
            "hint": (
                f"异网连锡高危！焊盘 {p1['id']}({p1['net']}) ↔ {p2['id']}({p2['net']}) 阻焊桥仅 {val_s}："
                f"若焊盘铜边距 ≥6mil，可将两焊盘 {mask_key} 由 2.0mil 下调至 1.0mil（桥宽 +2.0mil 达 ≥4.2mil，零动器件/走线；勿回传 -3937 锡膏哨兵值）"
            ),
        }
    target_m = "1.0mil" if (val_mil is not None and val_mil < 7 / 2) else "1.5mil"
    return {
        "diagnosis": "INTER_PAD_SOLDER_BRIDGE",
        "pads": pads_out,
        "hint": (
            f"相邻焊盘({p1['id']}[{p1['net']}] ↔ {p2['id']}[{p2['net']}])阻焊桥仅 {val_s}："
            f"可将两焊盘 {mask_key} 调整至 {target_m}（勿回传 -3937 锡膏哨兵值并须 get 回读验真）"
        ),
    }


def _diagnose_solder_coverage(ex, ey, layer_num, val_mil, near_tracks, board_idx):
    """区分阻焊开窗露线(coverage)属于同网出线机械误报还是真实异网露线高危。"""
    best_p = None
    best_d = 999999
    for pad in board_idx["pads"]:
        if not pad["is_th"] and layer_num is not None and pad["layer"] is not None and int(pad["layer"]) != int(layer_num):
            continue
        d = _pt_rot_rect_dist(ex, ey, pad["x"], pad["y"], pad["w"], pad["h"], pad.get("rotation", 0))
        if d < best_d:
            best_d = d
            best_p = pad
    if best_p is None or best_d > 30 or not near_tracks:
        return None
    ht = near_tracks[0]
    p_info = {"pad_id": best_p["id"], "net": best_p["net"], "size_mil": [round(best_p["w"], 1), round(best_p["h"], 1)]}
    if best_p["net"] and ht["net"] and best_p["net"] == ht["net"]:
        return {
            "diagnosis": "SAME_NET_COVERAGE_FP",
            "pad": p_info,
            "hint": f"同网出线机械误报：焊盘 {best_p['id']} 与命中走线 {ht['track_id']} 同属网络 {best_p['net']}，按官方说明可直接忽略/豁免",
        }
    return {
        "diagnosis": "DIFF_NET_EXPOSED_TRACK",
        "pad": p_info,
        "hint": (
            f"异网开窗露线高危！焊盘 {best_p['id']}({best_p['net']}) 阻焊开窗紧邻异网走线 {ht['track_id']}({ht['net']})，"
            f"实测 {round(val_mil, 2) if val_mil is not None else '-'}mil，易连锡短路，请拉远异网走线或微缩焊盘阻焊扩展"
        ),
    }


def inspect_dfm_categories(data, categories, board_idx=None, severity_filter="ALL", limit=50):
    """按类别展开全部 DFM 采样告警点，附精确 EDA 坐标、同层命中图元 ID 与自动诊断标签。"""
    cat_set = {c.strip() for c in categories if c and c.strip()}
    sev_filter = str(severity_filter or "ALL").upper()
    gko_origin_mil = _extract_gko_origin_mil(data)
    layers_count = ((data.get("check") or {}).get("board_base_info") or {}).get("cu_layers")
    rf_re = re.compile(r"(^|[^A-Z0-9])(RF|ANT|WIFI|BT|BLE|GPS|LTE|4G|5G|TEST|TP)($|[^A-Z0-9])", re.IGNORECASE)

    grouped = {}
    for act in data.get("actions") or []:
        cats = act.get("categories") or []
        for lr in act.get("results") or []:
            layer_name = lr.get("layer") or ""
            layer_num = _layer_name_to_num(layer_name)
            for m in lr.get("meas") or []:
                cn = m.get("cat_num")
                if cn is None or cn >= len(cats):
                    continue
                cat_obj = cats[cn]
                cat_key = cat_obj.get("name") or ""
                if cat_set and cat_key not in cat_set:
                    continue
                val = _meas_value_mil(m)
                coord = _meas_coord_mil(m)
                rng = cat_obj.get("range")
                if isinstance(rng, list) and len(rng) >= 2 and val is not None:
                    if val < float(rng[0]):
                        sev = "RED"
                    elif val < float(rng[1]):
                        sev = "ORANGE"
                    else:
                        sev = "GREEN"
                else:
                    sev = "ORANGE"
                if sev_filter != "ALL" and sev != sev_filter:
                    continue

                item = {
                    "category": cat_key,
                    "title": cat_obj.get("title") or cat_key,
                    "severity": sev,
                    "layer": layer_name,
                    "layer_num": layer_num,
                    "val_mil": round(val, 2) if val is not None else None,
                    "val_mm": round(val * MIL_TO_MM, 4) if val is not None else None,
                    "range_mil": rng,
                    "coord_mil": coord,
                    "name1": m.get("name1"),
                    "name2": m.get("name2"),
                }

                if coord and board_idx:
                    ex = float(coord[0]) - gko_origin_mil[0] + board_idx["eda_min_x"]
                    ey = float(coord[1]) - gko_origin_mil[1] + board_idx["eda_min_y"]
                    item["eda_coord_mil"] = [round(ex, 2), round(ey, 2)]

                    near_tracks = []
                    for x1, y1, x2, y2, tid, tnet, tlyr, tw in board_idx["tracks"]:
                        if layer_num is not None and tlyr is not None and int(tlyr) != layer_num:
                            continue
                        d = math.sqrt(_pt_seg_dist2(ex, ey, x1, y1, x2, y2))
                        edge_d = d - (tw / 2)
                        if d <= 40:
                            near_tracks.append({
                                "track_id": tid,
                                "net": tnet,
                                "layer": tlyr,
                                "width_mil": round(tw, 2),
                                "dist_mil": round(d, 2),
                                "edge_dist_mil": round(edge_d, 2),
                                "p1": [round(x1, 2), round(y1, 2)],
                                "p2": [round(x2, 2), round(y2, 2)],
                            })
                    near_tracks.sort(key=lambda t: (t["edge_dist_mil"], t["dist_mil"]))
                    item["near_tracks"] = near_tracks[:4]

                    if cat_key == "line_stub" and near_tracks and near_tracks[0]["dist_mil"] <= 6:
                        ht = near_tracks[0]
                        c1 = _count_endpoint_connections(ht["p1"][0], ht["p1"][1], ht["net"], layer_num, ht["track_id"], board_idx)
                        c2 = _count_endpoint_connections(ht["p2"][0], ht["p2"][1], ht["net"], layer_num, ht["track_id"], board_idx)
                        item["endpoint_conn"] = {"p1": c1, "p2": c2}
                        # 检查线段中段是否穿过或擦角接触同网络焊盘/过孔（探出焊盘外的过冲/擦角虚搭残头严禁整段删除）
                        mid_anchors = []
                        sx, sy = ht["p1"][0], ht["p1"][1]
                        tx, ty = ht["p2"][0], ht["p2"][1]
                        ht_w = ht.get("width_mil") or 6
                        for pad in board_idx["pads"]:
                            if pad["net"] != ht["net"]:
                                continue
                            if not pad["is_th"] and layer_num is not None and pad["layer"] is not None and int(pad["layer"]) != layer_num:
                                continue
                            pw, ph = pad["w"], pad["h"]
                            pad_rad = (max(pw, ph) / 2 + ht_w / 2 + 4) if max(pw, ph) > 0 else (10 + ht_w / 2)
                            # 快速初筛后用精确旋转矩形线段距离判定（捕获斜线以铜皮边沿擦角虚搭焊盘的情形）
                            if _pt_seg_dist2(pad["x"], pad["y"], sx, sy, tx, ty) <= pad_rad * pad_rad * 2:
                                d_rect = _seg_rot_rect_dist(sx, sy, tx, ty, pad["x"], pad["y"], pw, ph, pad.get("rotation", 0))
                                if d_rect <= (ht_w / 2 + 2):
                                    d_p1 = math.hypot(pad["x"] - sx, pad["y"] - sy)
                                    d_p2 = math.hypot(pad["x"] - tx, pad["y"] - ty)
                                    # 排除端点本身已落在焊盘内的普通引出段，只保留中段穿越或擦角过冲
                                    p1_in = _pt_rot_rect_dist(sx, sy, pad["x"], pad["y"], pw, ph, pad.get("rotation", 0)) <= 3
                                    p2_in = _pt_rot_rect_dist(tx, ty, pad["x"], pad["y"], pw, ph, pad.get("rotation", 0)) <= 3
                                    if (not p1_in) and (not p2_in) and d_p1 > 4 and d_p2 > 4:
                                        px_t, py_t = pad["x"], pad["y"]
                                        if d_rect > 0:
                                            # 铜皮仅边沿擦角虚搭，不可简单直线截短，须改线正中接入焊盘中心
                                            mid_anchors.append(("pad_corner_graze", pad["id"], round(px_t, 4), round(py_t, 4)))
                                        else:
                                            if abs(sy - ty) <= 1 / 10:
                                                py_t = sy
                                            elif abs(sx - tx) <= 1 / 10:
                                                px_t = sx
                                            mid_anchors.append(("pad", pad["id"], round(px_t, 4), round(py_t, 4)))
                        for vx, vy, vid, vnet, _vl, _vh, _vo in board_idx["vias"]:
                            if vnet != ht["net"]:
                                continue
                            if _pt_seg_dist2(vx, vy, sx, sy, tx, ty) <= 16:
                                d_p1 = math.hypot(vx - sx, vy - sy)
                                d_p2 = math.hypot(vx - tx, vy - ty)
                                if d_p1 > 4 and d_p2 > 4:
                                    mid_anchors.append(("via", vid, round(vx, 2), round(vy, 2)))
                        # 同步检查中段是否与同层同网络其他走线端点搭接（如宽电源干线中段分支，严禁整段删除）
                        for ox1, oy1, ox2, oy2, otid, onet, olyr, otw in board_idx["tracks"]:
                            if otid == ht["track_id"] or onet != ht["net"]:
                                continue
                            if layer_num is not None and olyr is not None and int(olyr) != layer_num:
                                continue
                            touch_r = (ht_w + (otw or 6)) / 2
                            tr2 = touch_r * touch_r
                            for ex_o, ey_o in ((ox1, oy1), (ox2, oy2)):
                                if _pt_seg_dist2(ex_o, ey_o, sx, sy, tx, ty) <= tr2:
                                    d_p1 = math.hypot(ex_o - sx, ey_o - sy)
                                    d_p2 = math.hypot(ex_o - tx, ey_o - ty)
                                    if d_p1 > 4 and d_p2 > 4:
                                        px_t, py_t = ex_o, ey_o
                                        if abs(sy - ty) <= 1 / 10:
                                            py_t = sy
                                        elif abs(sx - tx) <= 1 / 10:
                                            px_t = sx
                                        mid_anchors.append(("track_branch", otid, round(px_t, 2), round(py_t, 2)))
                        if rf_re.search(ht["net"] or ""):
                            item["diagnosis"] = "RF_OR_TEST_SUSPECT"
                            item["hint"] = "疑似射频/测试网络支路，严禁盲删"
                        elif (c1["total"] == 0) != (c2["total"] == 0):
                            free_end = "p1" if c1["total"] == 0 else "p2"
                            fx, fy = (sx, sy) if free_end == "p1" else (tx, ty)
                            if mid_anchors:
                                # 取离自由端最近的同网络焊盘/过孔/支线搭接点作为截短锚点，避免把靠近自由端的同网对象一并截断
                                mid_anchors.sort(key=lambda a: (a[2] - fx) ** 2 + (a[3] - fy) ** 2)
                                ak, aid, ax, ay = mid_anchors[0]
                                item["diagnosis"] = "OVERHANG_STUB_TRIM"
                                item["trim_anchor"] = {"kind": ak, "id": aid, "coord_mil": [ax, ay], "free_end": free_end}
                                if ak == "pad_corner_graze":
                                    item["hint"] = (
                                        f"擦角虚搭过冲裸线头（{free_end} 端探出悬空，且中段仅靠铜皮边沿擦角虚搭同网络焊盘 {aid} @({ax},{ay})）："
                                        f"严禁整段删除（会直接断网开路）！请改线截短并用 45°/轴向走线正中接入焊盘 ({ax},{ay})"
                                    )
                                else:
                                    extra_tip = "（若与支线端点略有偏心，补一条短接线段精确对齐以防 DANGLING_STUB）" if ak == "track_branch" else ""
                                    item["hint"] = (
                                        f"过冲裸线头（{free_end} 端探出悬空，但中段经过同网络 {ak}={aid} @({ax},{ay})）："
                                        f"严禁整段删除（会断网）！请修改 line={ht['track_id']} 将 {free_end} 端截短至 ({ax},{ay}){extra_tip}"
                                    )
                            else:
                                item["diagnosis"] = "TRUE_DEAD_END_STUB"
                                item["hint"] = f"单端悬空残线（p1连接={c1['total']}，p2连接={c2['total']}），核实无特殊用途后可直接删除 line={ht['track_id']}"
                        elif c1["total"] == 0 and c2["total"] == 0:
                            if mid_anchors:
                                ak, aid, ax, ay = mid_anchors[0]
                                item["diagnosis"] = "OVERHANG_STUB_TRIM"
                                item["trim_anchor"] = {"kind": ak, "id": aid, "coord_mil": [ax, ay], "free_end": "both"}
                                item["hint"] = f"中段经过同网络 {ak}={aid} @({ax},{ay})，请核实后修剪两端过冲，勿盲删"
                            else:
                                item["diagnosis"] = "ISOLATED_STUB"
                                item["hint"] = f"孤立悬浮残线（两端均无连接），核实后可删除 line={ht['track_id']}"
                        else:
                            item["diagnosis"] = "CONNECTED_OR_PAD_EXIT"
                            item["hint"] = f"两端均有邻接对象（p1={c1['total']}，p2={c2['total']}），可能是焊盘出线偏心/叠线，切勿直接删除整段"
                    elif cat_key == "line2line_same":
                        close_t = [t for t in near_tracks if t["edge_dist_mil"] <= 12]
                        by_net = {}
                        for t in close_t:
                            by_net.setdefault(t["net"], []).append(t)
                        pair_net = next((n for n, ts in by_net.items() if len(ts) >= 2), None)
                        has_r8 = (m.get("name1") == "r8" or m.get("name2") == "r8")
                        if pair_net:
                            item["diagnosis"] = "SAME_NET_TRACK_PAIR"
                            t_ids = ", ".join(t["track_id"] for t in by_net[pair_net][:3])
                            item["hint"] = f"同网络 {pair_net} 真实走线过近（{t_ids}），请微调或合并冗余并行段"
                        elif has_r8 and close_t and layer_num is not None and (layer_num, close_t[0]["net"]) in board_idx.get("pour_net_layers", set()):
                            item["diagnosis"] = "POUR_OUTLINE_FP"
                            item["hint"] = (
                                f"覆铜 8mil 描边假阳性：仅命中 1 条 {close_t[0]['net']} 走线({close_t[0]['track_id']})，"
                                "另一侧 r8 为 EDA 导出同网络覆铜轮廓的 0.2mm(8mil) 描边，非双走线过近，请直接跳过/豁免，严禁手工解析 Gerber"
                            )
                        else:
                            item["diagnosis"] = "NEEDS_REVIEW"
                            item["hint"] = "未直接匹配到双走线对，请核实是否为覆铜/填充/异形焊盘边沿，无法确认则跳过登记"
                    elif cat_key in ("hole_on_pad", "via2pad"):
                        vinfo = _classify_via_in_pad(ex, ey, layer_num, m.get("name1"), m.get("name2"), board_idx, layers_count=layers_count)
                        item["diagnosis"] = vinfo["diagnosis"]
                        item["hint"] = vinfo["hint"]
                        if vinfo.get("via"):
                            item["near_via"] = vinfo["via"]
                        if vinfo.get("pad"):
                            item["near_pad"] = vinfo["pad"]
                        item["eff_pad_size_mil"] = vinfo.get("eff_pad_size_mil")
                        if vinfo["diagnosis"] in ("FINE_PITCH_PAD_PIERCED", "NORMAL_SMD_VIA_IN_PAD") and vinfo.get("via"):
                            nv = vinfo["via"]
                            reloc = _suggest_via_relocation(
                                nv["coord_mil"][0], nv["coord_mil"][1], nv["net"], nv["via_id"], nv["outer_mil"], board_idx
                            )
                            reloc_stage = 1
                            suggested_outer = nv["outer_mil"]
                            if not reloc["feasible"]:
                                # 二阶段快筛：扩大半径至 85mil（优先保原外径，无解且孔径<=12mil 时再试 20mil 常规外径）
                                reloc2 = _suggest_via_relocation(
                                    nv["coord_mil"][0], nv["coord_mil"][1], nv["net"], nv["via_id"], nv["outer_mil"], board_idx,
                                    search_rad_mil=85, step_mil=5,
                                )
                                if reloc2["feasible"]:
                                    reloc = reloc2
                                    reloc_stage = 2
                                elif nv["hole_mil"] <= 12 and nv["outer_mil"] > 20:
                                    reloc2b = _suggest_via_relocation(
                                        nv["coord_mil"][0], nv["coord_mil"][1], nv["net"], nv["via_id"], 20, board_idx,
                                        search_rad_mil=85, step_mil=5,
                                    )
                                    if reloc2b["feasible"]:
                                        reloc = reloc2b
                                        reloc_stage = 2
                                        suggested_outer = 20
                            if not reloc["feasible"] and nv["hole_mil"] <= 16:
                                # 三阶段微移/缩环解救：允许 4mil 起小步沿原线滑移 + 缩环至 12/20mil，强制外铜环距同网焊盘 >=4.5mil（防反生 pad2pad 红项，且 via2pad >=8.5mil）
                                reloc3 = _suggest_via_relocation(
                                    nv["coord_mil"][0], nv["coord_mil"][1], nv["net"], nv["via_id"], 20, board_idx,
                                    search_rad_mil=30, step_mil=2, min_move_mil=4, pad_clear_mil=9 / 2,
                                )
                                if reloc3["feasible"]:
                                    reloc = reloc3
                                    reloc_stage = 3
                                    suggested_outer = 20
                            reloc["stage"] = reloc_stage
                            reloc["suggested_outer_mil"] = suggested_outer
                            item["relocation"] = reloc
                            if reloc["feasible"]:
                                bc = reloc["best"]
                                if reloc_stage == 1:
                                    tag = "【就近可移】"
                                elif reloc_stage == 3:
                                    shrink_s = "缩孔/缩环至12/20mil+" if (nv["outer_mil"] > 20 or nv["hole_mil"] > 12) else ""
                                    tag = f"【微移可救({shrink_s}防pad2pad>=4.5mil)】"
                                elif suggested_outer < nv["outer_mil"]:
                                    tag = f"【远距/缩环可移(外径 {round(nv['outer_mil'],1)}→{suggested_outer}mil)】"
                                else:
                                    tag = "【远距可移】"
                                item["hint"] += (
                                    f"；{tag}推荐落脚 EDA({bc['coord_mil'][0]},{bc['coord_mil'][1]})"
                                    f"（移距 {bc['dist_mil']}mil，余量 +{bc['min_margin_mil']}mil；首段沿焊盘轴向直出、轴向受阻改垂直直出，再 45° 折线连孔）"
                                )
                            else:
                                item["hint"] += (
                                    f"；【局部夹死】85mil 内最优余量 {reloc['max_margin_mil']}mil（主阻挡 {reloc['primary_blocker']}），"
                                    "单批移孔建议直接跳过，勿手写网格搜索"
                                )
                    elif cat_key == "bridge":
                        br_info = _diagnose_solder_bridge(ex, ey, layer_num, val, board_idx)
                        if br_info:
                            item["diagnosis"] = br_info["diagnosis"]
                            item["bridge_pads"] = br_info["pads"]
                            item["hint"] = br_info["hint"]
                    elif cat_key == "coverage":
                        cov_info = _diagnose_solder_coverage(ex, ey, layer_num, val, near_tracks, board_idx)
                        if cov_info:
                            item["diagnosis"] = cov_info["diagnosis"]
                            if cov_info.get("pad"):
                                item["near_pad"] = cov_info["pad"]
                            item["hint"] = cov_info["hint"]
                    elif cat_key in ("pth2line", "npth2line", "hole2line"):
                        hinfo = _diagnose_hole_to_line(ex, ey, layer_num, m.get("name1"), val, near_tracks, board_idx)
                        if hinfo:
                            item["diagnosis"] = hinfo["diagnosis"]
                            item["near_hole"] = hinfo["hole"]
                            item["push_advice"] = {
                                "direction": hinfo["push_dir"],
                                "min_push_mil": hinfo["push_mil"],
                                "outer_blockers": hinfo["outer_blockers"],
                            }
                            item["hint"] = hinfo["hint"]
                    elif cat_key == "pad2pad":
                        p2p = _diagnose_pad_to_pad(ex, ey, layer_num, m.get("name1"), m.get("name2"), val, board_idx)
                        if p2p:
                            item["diagnosis"] = p2p["diagnosis"]
                            item["hint"] = p2p["hint"]
                            if p2p.get("via"):
                                item["near_via"] = p2p["via"]
                            if p2p.get("pad"):
                                item["near_pad"] = p2p["pad"]
                            if p2p.get("relocation"):
                                item["relocation"] = p2p["relocation"]

                grouped.setdefault(cat_key, []).append(item)

    result_cats = {}
    for k, items in grouped.items():
        items.sort(key=lambda x: (x["val_mil"] if x["val_mil"] is not None else 999999, x.get("layer_num") or 9))
        result_cats[k] = {
            "total_matched": len(items),
            "shown": min(len(items), limit),
            "items": items[:limit],
        }
    avail_cats = sorted({
        c.get("name") for act in (data.get("actions") or [])
        for c in (act.get("categories") or []) if c.get("name")
    })
    return {
        "schema_version": 1,
        "categories_requested": sorted(cat_set),
        "available_categories": avail_cats,
        "severity_filter": sev_filter,
        "eda_lookup_enabled": bool(board_idx),
        "results": result_cats,
    }


def render_inspect_report(rep):
    lines = []
    for cat, block in (rep.get("results") or {}).items():
        lines.append(f"=== {cat}（匹配 {block['total_matched']} 条，展示 {block['shown']} 条）===")
        for idx, it in enumerate(block["items"], 1):
            eda_c = it.get("eda_coord_mil")
            coord_s = f"EDA({eda_c[0]},{eda_c[1]})" if eda_c else f"DFM{tuple(it['coord_mil'])}" if it.get("coord_mil") else "-"
            val_s = f"{it['val_mil']}mil" if it.get("val_mil") is not None else "-"
            diag = f" [{it['diagnosis']}]" if it.get("diagnosis") else ""
            lines.append(
                f"  #{idx:02d} [{it['severity']}] L{it.get('layer_num') or '?'} val={val_s} {it.get('name1')}/{it.get('name2')} @ {coord_s}{diag}"
            )
            if it.get("near_hole"):
                nh = it["near_hole"]
                lock_s = " LOCKED" if nh.get("locked") else ""
                p_s = "PTH" if nh.get("plated") else "NPTH"
                lines.append(
                    f"      hole={nh['hole_id']} ({p_s}{lock_s}) dia={nh['hole_mil']}mil @{tuple(nh['coord_mil'])}"
                )
            if it.get("near_via") or it.get("near_pad"):
                vp = []
                if it.get("near_via"):
                    nv = it["near_via"]
                    vp.append(f"via={nv['via_id']} net={nv['net']} hole={nv['hole_mil']}mil @{tuple(nv['coord_mil'])}")
                if it.get("near_pad"):
                    npd = it["near_pad"]
                    vp.append(f"pad={npd['pad_id']} net={npd['net']} size={npd['size_mil']}mil")
                lines.append("      " + " | ".join(vp))
            if it.get("bridge_pads"):
                bp = " ↔ ".join(f"pad={p['pad_id']}({p['net']}) sz={p['size_mil']}mil" for p in it["bridge_pads"][:2])
                lines.append("      " + bp)
            for t in (it.get("near_tracks") or [])[:2]:
                lines.append(
                    f"      line={t['track_id']} net={t['net']} w={t['width_mil']} edge_d={t['edge_dist_mil']}mil {tuple(t['p1'])}->{tuple(t['p2'])}"
                )
            if it.get("hint"):
                lines.append(f"      -> {it['hint']}")
    if not lines:
        avail = ", ".join(rep.get("available_categories") or [])
        lines.append(f"未匹配到符合条件的 DFM 告警记录（请使用 DFM 类别名而非诊断标签；可用类别：{avail}）。")
    return "\n".join(lines)


def cmd_inspect(a):
    try:
        data = load_dfm_json(a.input)
        board_idx = _load_board_index(a.board_json)
        cats = [c.strip() for c in str(a.category).split(",") if c.strip()]
        rep = inspect_dfm_categories(
            data,
            categories=cats,
            board_idx=board_idx,
            severity_filter=a.severity,
            limit=a.limit,
        )
    except Exception as e:
        print(f"BLOCKED: 展开 DFM 明细失败：{e}", file=sys.stderr)
        return 2

    if a.json_out:
        out_p = Path(a.json_out)
        if out_p.exists() and not a.overwrite:
            print(f"BLOCKED: 输出文件已存在，拒绝覆盖：{out_p}（如需覆盖请传 --overwrite）", file=sys.stderr)
            return 2
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")

    print(render_inspect_report(rep))
    return 0


def main(argv=None):
    _utf8()
    ap = argparse.ArgumentParser(description="嘉立创 DFM 客户端一键自动检测与 dfm.zip 智能解析（纯标准库）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="一键导入 Gerber 到嘉立创 DFM、执行 PCB 检查、导出 dfm.zip 并智能解析汇总")
    r.add_argument("--gerber", help="待检 Gerber zip 路径（与 --from-eda 二选一）")
    r.add_argument("--from-eda", action="store_true", help="先自动调用 export_gerber.py 从当前 EDA 导出 Gerber，再送入 DFM")
    r.add_argument("--name", default="Gerber", help="配合 --from-eda 使用的导出名前缀（默认 Gerber）")
    r.add_argument("--out-dir", required=True, help="导出目录（将写入 dfm-result/dfm.zip 等产物）")
    r.add_argument("--dfm-exe", help="可选：dfmapp.exe 绝对路径（未运行且不在默认路径时指定）")
    r.add_argument("--board-json", help="可选：snapshot-board 生成的 board.json，用于将 DFM 坐标反查回 EDA 器件位号与网络")
    r.add_argument("--waivers", help="可选：已核实的合法工程豁免清单 JSON（如 GND 缝合/散热过孔、板边接口、非波峰焊治具）")
    r.add_argument("--timeout", type=int, default=300, help="等待 DFM 分析完成超时秒数（默认 300）")
    r.add_argument("--strict-silk", action="store_true", help="将丝印红项也计为阻断（默认仅高危核心制造红项计为 BLOCK）")
    r.add_argument("--json-out", help="可选：结构化汇总 JSON 输出路径")
    r.add_argument("--overwrite", action="store_true", help="允许覆盖已有 --json-out 文件")

    p = sub.add_parser("parse", help="离线解析已导出的 dfm.zip 或 dfm.json，支持过孔误报过滤与 EDA 坐标反查")
    p.add_argument("input", help="dfm.zip 或 dfm.json 路径")
    p.add_argument("--gerber", help="可选：对应的 Gerber zip（用于读取 Via 钻孔坐标，自动过滤 pth_ar 过孔误报）")
    p.add_argument("--board-json", help="可选：snapshot-board 生成的 board.json，用于坐标反查最近位号与网络")
    p.add_argument("--waivers", help="可选：已核实的合法工程豁免清单 JSON")
    p.add_argument("--strict-silk", action="store_true", help="将丝印红项也计为阻断")
    p.add_argument("--json-out", help="可选：结构化汇总 JSON 输出路径")
    p.add_argument("--overwrite", action="store_true", help="允许覆盖已有 --json-out 文件")

    ins = sub.add_parser("inspect", help="按类别展开全部 DFM 告警点，直接输出 EDA 坐标、同层命中 track_id 与自动诊断（无需手写脚本解压 dfm.zip）")
    ins.add_argument("input", help="dfm.zip 或 dfm.json 路径")
    ins.add_argument("--category", required=True, help="逗号分隔的 DFM 类别名（如 line_stub,line2line_same）")
    ins.add_argument("--board-json", help="推荐：snapshot-board 生成的 board.json，用于 EDA 精确坐标校准、命中 track_id 与自动诊断")
    ins.add_argument("--severity", default="ALL", choices=["ALL", "RED", "ORANGE", "GREEN"], help="按等级过滤（默认 ALL）")
    ins.add_argument("--limit", type=int, default=50, help="每个类别最多展示条数（默认 50）")
    ins.add_argument("--json-out", help="可选：明细 JSON 输出路径")
    ins.add_argument("--overwrite", action="store_true", help="允许覆盖已有 --json-out 文件")

    a = ap.parse_args(argv)
    if a.cmd == "run":
        return cmd_run(a)
    if a.cmd == "inspect":
        return cmd_inspect(a)
    return _finish_parse(a.input, a.json_out, a.overwrite, a.strict_silk, gerber_zip=a.gerber, board_json=a.board_json, waivers_path=a.waivers)


if __name__ == "__main__":
    sys.exit(main())
