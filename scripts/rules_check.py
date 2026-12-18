#!/usr/bin/env python3
"""规则门禁：核对 EDA 里的**设计规则配置本身**是否低于嘉立创工艺。

为什么需要：EDA 的 DRC 只按当前规则查；规则被设松了，DRC 照样放行，板子却可能做不出来。
所以线距/焊盘距/孔环/板边这些几何检查交给 EDA 自己的 DRC，本脚本只保证"给 DRC 的尺子"不低于嘉立创工艺。

输入：规则配置 JSON（`pcb_Drc.getCurrentRuleConfiguration()` 的返回，或 getAllRuleConfigurations 里某项）。
      也可用 --preset 直接读 data/rule-presets/_all_raw.json 里的嘉立创官方预设做对照。
做法：从配置里取出"规则允许的最小值"，当作实测值交给 spec_check 的三档判定。
      注意这是规则值，不是设计实测值——报告里会明确标注。

退出码：0 规则不低于工艺极限；1 存在低于极限的规则；2 BLOCKED（缺工艺声明/读不到配置）。
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spec_check as sc  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PRESETS = ROOT / "data" / "rule-presets" / "_all_raw.json"

DUMP_JS = (
    "const raw = await eda.pcb_Drc.getCurrentRuleConfiguration();\n"
    "const cfg = (raw && typeof raw === 'object' && raw.config) ? raw.config : raw;\n"
    "let diffPairs = [];\n"
    "try {\n"
    "  if (eda.pcb_Drc && typeof eda.pcb_Drc.getAllDifferentialPairs === 'function') {\n"
    "    const dps = await eda.pcb_Drc.getAllDifferentialPairs();\n"
    "    if (Array.isArray(dps)) diffPairs = dps;\n"
    "  }\n"
    "} catch (_) {}\n"
    "const name = (raw && typeof raw === 'object' && raw.name) ? raw.name : null;\n"
    "return { name, config: cfg, cfg, differentialPairs: diffPairs };"
)


def _oz_key(oz):
    return f"copperThickness{sc._fmt_oz(oz)}oz"


def _cell(table, rows, a, b):
    """下三角矩阵取值；越界返回 None。"""
    i, j = rows.index(a), rows.index(b)
    if i < j:
        i, j = j, i
    try:
        return table[i][j]
    except (IndexError, TypeError):
        return None


def _unit_scale(section, label):
    """把规则段 unit 转为 mm 系数；不支持的单位抛 ValueError（BLOCKED，拒绝把 mil 当 mm）。"""
    u = str((section or {}).get("unit") or "mm").strip().lower()
    if u == "mm":
        return 1.0
    if u == "mil":
        return 0.0254
    if u in ("in", "inch"):
        return 25.4
    raise ValueError(f"{label} 使用不支持的单位 unit={u!r}（仅支持 mm/mil/inch）")


def _scaled(val, scale):
    return (float(val) * scale) if isinstance(val, (int, float)) and not isinstance(val, bool) else None


def _is_inner_layer_key(k):
    """4.1.128 分层字典键名识别：数字层号 >=15 或含 inner 视为内层，1/2/top/bottom 视为外层。"""
    s = str(k).strip().lower()
    if s.isdigit():
        return int(s) >= 15
    return "inner" in s


def _extract_track_min(track, scale, layer_filter=None):
    """兼容 4.1.93 (form.strokeWidthMin) 与 4.1.128 (form.data.<layer>.minValue)，支持按外层/内层过滤。"""
    form = track.get("form") if isinstance(track, dict) else None
    if not isinstance(form, dict):
        return None
    if "strokeWidthMin" in form:
        if layer_filter == "inner":
            return None
        return _scaled(form["strokeWidthMin"], scale)
    data = form.get("data")
    if isinstance(data, dict) and data:
        vals = []
        for k, v in data.items():
            if not isinstance(v, dict):
                continue
            if layer_filter == "outer" and _is_inner_layer_key(k):
                continue
            if layer_filter == "inner" and not _is_inner_layer_key(k):
                continue
            sv = _scaled(v.get("minValue"), scale)
            if sv is not None:
                vals.append(sv)
        if vals:
            return min(vals)
    return None


def _extract_spacing_tables(ss, layer_filter=None):
    """兼容 4.1.93 (table) 与 4.1.128 (tables.<layer>.content)，支持按外层/内层过滤。"""
    if not isinstance(ss, dict):
        return []
    if isinstance(ss.get("table"), list):
        return [] if layer_filter == "inner" else [ss["table"]]
    tables = ss.get("tables")
    if isinstance(tables, dict):
        out = []
        for k, v in tables.items():
            if not (isinstance(v, dict) and isinstance(v.get("content"), list)):
                continue
            if layer_filter == "outer" and _is_inner_layer_key(k):
                continue
            if layer_filter == "inner" and not _is_inner_layer_key(k):
                continue
            out.append(v["content"])
        return out
    return []


def _min_cell_across(tables, rows, a, b, scale):
    vals = [_scaled(_cell(tab, rows, a, b), scale) for tab in tables]
    vals = [v for v in vals if v is not None]
    return min(vals) if vals else None


def extract_measurements(cfg, oz, inner_oz=None):
    """返回 ({key: 规则值(mm)}, [说明])。取不到的键不放进去（→ NEEDS_EVIDENCE，不猜）。
    当传入与外层不同的 inner_oz 时，外层仅提取外层(1/2)规则，避免外层厚铜(如 2oz)误杀内层 0.5oz/1oz 细线。
    """
    m, notes = {}, []
    ozk = _oz_key(oz)
    separate_inner = inner_oz is not None and float(inner_oz) != float(oz)
    lfilter = "outer" if separate_inner else None
    try:
        track = cfg["Physics"]["Track"].get(ozk)
        if track:
            s = _unit_scale(track, f"Physics.Track.{ozk}")
            val = _extract_track_min(track, s, layer_filter=lfilter)
            if val is None and lfilter == "outer":
                val = _extract_track_min(track, s, layer_filter=None)
            m["min_track_width"] = val
            if m["min_track_width"] is None:
                notes.append(f"线宽规则 {ozk} 结构无法识别，未核对线宽")
        else:
            notes.append(f"线宽规则里没有 {ozk}，未核对线宽")
    except (KeyError, TypeError, AttributeError):
        notes.append("读不到 Physics.Track")
    try:
        t = cfg["Spacing"]["Safe Spacing"].get(ozk)
        if t:
            s = _unit_scale(t, f"Spacing.Safe Spacing.{ozk}")
            rows = t["row"]
            tabs = _extract_spacing_tables(t, layer_filter=lfilter)
            if not tabs and lfilter == "outer":
                tabs = _extract_spacing_tables(t, layer_filter=None)
            if tabs:
                m["min_track_space"] = _min_cell_across(tabs, rows, "Track", "Track", s)
                pt = [_min_cell_across(tabs, rows, "SMD Pad", "Track", s),
                      _min_cell_across(tabs, rows, "TH Pad", "Track", s)]
                pt = [v for v in pt if v is not None]
                if pt:
                    m["min_pad_to_track"] = min(pt)
                m["min_mask_bridge"] = _min_cell_across(tabs, rows, "SMD Pad", "SMD Pad", s)
                edge = [_min_cell_across(tabs, rows, "Board Outline", k, s)
                        for k in ("Track", "SMD Pad", "TH Pad", "Via")]
                edge = [v for v in edge if v is not None]
                if edge:
                    m["min_copper_to_edge"] = min(edge)
            else:
                notes.append(f"安全间距 {ozk} 缺少 table/tables，未核对间距类规则")
        else:
            notes.append(f"安全间距里没有 {ozk}，未核对间距类规则")
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        if isinstance(e, ValueError) and "不支持的单位" in str(e):
            raise
        notes.append("读不到 Spacing.Safe Spacing")
    try:
        vs = cfg["Physics"]["Via Size"]["viaSize"]
        s = _unit_scale(vs, "Physics.Via Size")
        v = vs["form"]
        m["min_plated_drill"] = _scaled(v["viaInnerdiameterMin"], s)
        m["min_via_outer"] = _scaled(v["viaOuterdiameterMin"], s)
    except (KeyError, TypeError, AttributeError):
        notes.append("读不到 Physics.Via Size")
    try:
        oc = cfg["Spacing"]["Other Spacing"]["otherClearance"]
        s = _unit_scale(oc, "Spacing.Other Spacing")
        m["min_via_hole_edge_gap"] = _scaled(oc["form"]["hole2Hole"], s)
    except (KeyError, TypeError, AttributeError):
        notes.append("读不到 Other Spacing.hole2Hole")
    try:
        sme = cfg["Expansion"]["Solder Mask Expansion"]["solderMaskExpansion"]
        s = _unit_scale(sme, "Expansion.Solder Mask Expansion")
        f = sme["form"]
        m["min_mask_expansion"] = min(_scaled(f["padToplayerExpansion"], s), _scaled(f["padBottomlayerExpansion"], s))
    except (KeyError, TypeError, AttributeError):
        notes.append("读不到 Expansion.Solder Mask Expansion")
    if "min_mask_bridge" in m and "min_mask_expansion" in m and m["min_mask_expansion"] > 0:
        eff_bridge = m["min_mask_bridge"] - 2 * m["min_mask_expansion"]
        notes.append(
            f"阻焊桥口径提示：规则值 min_mask_bridge={m['min_mask_bridge']}mm 按嘉立创 LDI 1:1 焊盘间距口径对照；"
            f"若 Gerber 按当前单边扩展 {m['min_mask_expansion']}mm 出图，净开窗桥宽约为 {eff_bridge:.3f}mm，须以 gerber_guard 与工厂 LDI 规则复核"
        )
    notes.extend(extract_extra_rule_notes(cfg))
    return {k: v for k, v in m.items() if v is not None}, notes


def _min_table_value(tbl, scale, field="minValue"):
    if not isinstance(tbl, dict):
        return None
    data = tbl.get("data")
    if isinstance(data, dict):
        vals = [_scaled(v.get(field), scale) for v in data.values() if isinstance(v, dict)]
        vals = [v for v in vals if v is not None]
        if vals:
            return min(vals)
    return _scaled(tbl.get(field), scale)


def extract_extra_rule_notes(cfg):
    """回读工程内原生差分对、爬电距离、等长约束与自定义线宽规则，避免布线后才发现隐性 DRC 约束。"""
    notes = []
    if not isinstance(cfg, dict):
        return notes
    phys = cfg.get("Physics") if isinstance(cfg.get("Physics"), dict) else {}
    sp = cfg.get("Spacing") if isinstance(cfg.get("Spacing"), dict) else {}

    dp = phys.get("Differential Pair")
    if isinstance(dp, dict):
        dp_items = []
        for name, sec in dp.items():
            if not isinstance(sec, dict):
                continue
            try:
                s = _unit_scale(sec, f"Physics.Differential Pair.{name}")
            except ValueError:
                continue
            form = sec.get("form") if isinstance(sec.get("form"), dict) else {}
            w_min = _min_table_value(form.get("strokeWidthTables"), s, "minValue")
            w_def = _min_table_value(form.get("strokeWidthTables"), s, "defaultValue")
            g_min = _min_table_value(form.get("diffPairSpacingTables"), s, "minValue")
            # 兼容 4.1.128 原生字段拼写 differentailPairLenTolerMax 及标准拼写
            tol_raw = form.get("differentailPairLenTolerMax")
            if tol_raw is None:
                tol_raw = form.get("differentialPairLenTolerMax")
            tol_scale = s
            if form.get("toleranceUnit"):
                try:
                    tol_scale = _unit_scale({"unit": form.get("toleranceUnit")}, f"DiffPair.{name}.tol")
                except ValueError:
                    pass
            tol_mm = _scaled(tol_raw, tol_scale)
            parts = []
            if w_min is not None:
                parts.append(f"线宽≥{w_min:.3f}mm" + (f"(默认{w_def:.3f}mm)" if w_def is not None else ""))
            if g_min is not None:
                parts.append(f"对内间距≥{g_min:.3f}mm")
            if tol_mm is not None and tol_mm > 0:
                parts.append(f"等长容差≤{tol_mm:.3f}mm")
            if parts:
                dp_items.append(f"{name}({', '.join(parts)})")
        if dp_items:
            notes.append("工程原生差分对规则：" + "；".join(dp_items) + "（布线前请确认差分对成员网并满足等长/间距）")

    track_sec = phys.get("Track")
    if isinstance(track_sec, dict):
        custom_tracks = []
        for name, sec in track_sec.items():
            if not isinstance(sec, dict) or str(name).startswith("copperThickness"):
                continue
            try:
                s = _unit_scale(sec, f"Physics.Track.{name}")
            except ValueError:
                continue
            w_min = _extract_track_min(sec, s)
            if w_min is not None:
                custom_tracks.append(f"{name}(≥{w_min:.3f}mm)")
        if custom_tracks:
            notes.append("工程自定义网络类/线宽规则：" + "；".join(custom_tracks))

    creep = sp.get("Creepage Distance")
    if isinstance(creep, dict):
        c_items = []
        for name, sec in creep.items():
            if not isinstance(sec, dict):
                continue
            try:
                s = _unit_scale(sec, f"Spacing.Creepage Distance.{name}")
            except ValueError:
                continue
            form = sec.get("form") if isinstance(sec.get("form"), dict) else {}
            cd = _scaled(form.get("creepageDistance"), s)
            if cd is not None and cd > 0:
                c_items.append(f"{name}({cd:.3f}mm)")
        if c_items:
            notes.append("工程原生爬电距离规则：" + "；".join(c_items))
    return notes


def _max_cell_across(tables, rows, a, b, scale):
    if a not in rows or b not in rows:
        return None
    vals = [_scaled(_cell(tab, rows, a, b), scale) for tab in tables]
    vals = [v for v in vals if v is not None]
    return max(vals) if vals else None


def _extract_diff_pair_rule(cfg):
    """提取差分对规则（线宽、间距、最大等长容差），兼容 4.1.93 与 4.1.128。"""
    out = {}
    try:
        dp_sec = cfg["Physics"]["Differential Pair"]
        dp = dp_sec.get("differentialPair") or next((v for v in dp_sec.values() if isinstance(v, dict)), None)
        if not isinstance(dp, dict):
            return out
        s = _unit_scale(dp, "Physics.Differential Pair")
        form = dp.get("form") or {}
        if not isinstance(form, dict):
            return out
        w_min = _min_table_value(form.get("strokeWidthTables"), s, "minValue")
        w_def = _min_table_value(form.get("strokeWidthTables"), s, "defaultValue")
        g_min = _min_table_value(form.get("diffPairSpacingTables"), s, "minValue")
        if w_min is not None:
            out["min_width_mm"] = round(w_min, 4)
        if w_def is not None:
            out["default_width_mm"] = round(w_def, 4)
        if g_min is not None:
            out["min_spacing_mm"] = round(g_min, 4)
        tol_raw = form.get("differentailPairLenTolerMax")
        if tol_raw is None:
            tol_raw = form.get("differentialPairLenTolerMax")
        if tol_raw is not None:
            tol_s = _unit_scale({"unit": form.get("toleranceUnit") or dp.get("unit") or "mm"}, "Physics.Differential Pair.tolerance")
            tol_mm = _scaled(tol_raw, tol_s)
            if tol_mm is not None:
                out["max_length_tolerance_mm"] = round(tol_mm, 4)
    except (KeyError, TypeError, AttributeError, ValueError):
        pass
    return out


def _extract_copper_zone_rule(cfg):
    """提取铺铜区连接方式（十字花热焊盘 vs 直连），帮助 P3 预判密板 SMD GND 是否需主动打地孔。"""
    out = {}
    try:
        cz = cfg["Plane"]["Copper Zone"]["copperRegion"]
        s = _unit_scale(cz, "Plane.Copper Zone")
        form = cz.get("form") or {}
        mode_map = {0: "thermal_spoke", 1: "direct"}
        for key, label in (("singleLayerPadModel", "single_layer_pad"), ("multiLayerPadModel", "multi_layer_pad")):
            sec = form.get(key)
            if isinstance(sec, dict) and isinstance(sec.get("data"), dict) and sec["data"]:
                first = next(iter(sec["data"].values()))
                if isinstance(first, dict):
                    cm = first.get("connectMode")
                    out[f"{label}_connect"] = mode_map.get(cm, cm)
                    lw = _scaled(first.get("lineWidth"), s)
                    lc = _scaled(first.get("lineClearance"), s)
                    if lw is not None:
                        out[f"{label}_spoke_width_mm"] = round(lw, 4)
                    if lc is not None:
                        out[f"{label}_spoke_clearance_mm"] = round(lc, 4)
    except (KeyError, TypeError, AttributeError, ValueError):
        pass
    return out


def extract_routing_constraints(cfg, oz, inner_oz=None, diff_pairs=None):
    """P1 定尺子→P3 手动布线硬约束速查卡（零裸阈值，全部来自当前 DRC 规则 JSON）。"""
    ozk = _oz_key(oz)
    separate_inner = inner_oz is not None and float(inner_oz) != float(oz)
    lfilter = "outer" if separate_inner else None
    card = {
        "copper_oz": oz,
        "min_track_width_mm": None,
        "clearances_mm": {},
        "strictest_copper_clearance_mm": None,
        "strictest_clearance_pair": None,
        "via": {},
        "differential_pair": _extract_diff_pair_rule(cfg),
        "defined_diff_pairs": [],
        "copper_zone": _extract_copper_zone_rule(cfg),
    }
    try:
        track = cfg["Physics"]["Track"].get(ozk)
        if track:
            s = _unit_scale(track, f"Physics.Track.{ozk}")
            val = _extract_track_min(track, s, layer_filter=lfilter)
            if val is None and lfilter == "outer":
                val = _extract_track_min(track, s, layer_filter=None)
            if val is not None:
                card["min_track_width_mm"] = round(val, 4)
    except (KeyError, TypeError, AttributeError, ValueError):
        pass
    try:
        t = cfg["Spacing"]["Safe Spacing"].get(ozk)
        if t:
            s = _unit_scale(t, f"Spacing.Safe Spacing.{ozk}")
            rows = t.get("row") or []
            tabs = _extract_spacing_tables(t, layer_filter=lfilter)
            if not tabs and lfilter == "outer":
                tabs = _extract_spacing_tables(t, layer_filter=None)
            if tabs and rows:
                pairs = [
                    ("track_to_track", "Track", "Track"),
                    ("smd_pad_to_track", "SMD Pad", "Track"),
                    ("th_pad_to_track", "TH Pad", "Track"),
                    ("via_to_track", "Via", "Track"),
                    ("smd_pad_to_via", "SMD Pad", "Via"),
                    ("th_pad_to_via", "TH Pad", "Via"),
                    ("via_to_via", "Via", "Via"),
                    ("smd_pad_to_smd_pad", "SMD Pad", "SMD Pad"),
                    ("copper_to_edge_track", "Board Outline", "Track"),
                    ("copper_to_edge_pad", "Board Outline", "SMD Pad"),
                ]
                copper_keys = ("track_to_track", "smd_pad_to_track", "th_pad_to_track",
                               "via_to_track", "smd_pad_to_via", "th_pad_to_via", "via_to_via")
                for ck, a, b in pairs:
                    v = _max_cell_across(tabs, rows, a, b, s)
                    if v is not None:
                        card["clearances_mm"][ck] = round(v, 4)
                copper_vals = [(ck, card["clearances_mm"][ck]) for ck in copper_keys if ck in card["clearances_mm"]]
                if copper_vals:
                    sk, sv = max(copper_vals, key=lambda kv: kv[1])
                    card["strictest_copper_clearance_mm"] = sv
                    card["strictest_clearance_pair"] = sk
    except (KeyError, TypeError, AttributeError, ValueError):
        pass
    try:
        vs = cfg["Physics"]["Via Size"]["viaSize"]
        s = _unit_scale(vs, "Physics.Via Size")
        f = vs["form"]
        for dst, src in (
            ("min_drill_mm", "viaInnerdiameterMin"),
            ("default_drill_mm", "viaInnerdiameterDefault"),
            ("min_outer_mm", "viaOuterdiameterMin"),
            ("default_outer_mm", "viaOuterdiameterDefault"),
        ):
            v = _scaled(f.get(src), s)
            if v is not None:
                card["via"][dst] = round(v, 4)
    except (KeyError, TypeError, AttributeError, ValueError):
        pass
    try:
        oc = cfg["Spacing"]["Other Spacing"]["otherClearance"]
        v = _scaled(oc["form"].get("hole2Hole"), _unit_scale(oc, "Spacing.Other Spacing"))
        if v is not None:
            card["via"]["min_hole_to_hole_mm"] = round(v, 4)
    except (KeyError, TypeError, AttributeError, ValueError):
        pass
    if isinstance(diff_pairs, list):
        for dp in diff_pairs:
            if isinstance(dp, dict):
                card["defined_diff_pairs"].append({
                    "name": dp.get("name"),
                    "positive": dp.get("positiveNet") or dp.get("posNet"),
                    "negative": dp.get("negativeNet") or dp.get("negNet"),
                })
    return card


def render_routing_constraints(card):
    """格式化 P3 手动布线硬约束速查卡，便于在画第一根线前锁定全部尺子。"""
    lines = ["【P3 布线硬约束速查卡（画第一根线前锁定，避免布完线才被 DRC 返工）】"]
    if card.get("min_track_width_mm") is not None:
        w = card["min_track_width_mm"]
        lines.append(f"  - 最小线宽：{w:.3f}mm ({w / 0.0254:.2f}mil)")
    if card.get("strictest_copper_clearance_mm") is not None:
        c = card["strictest_copper_clearance_mm"]
        t2t = card["clearances_mm"].get("track_to_track")
        t2t_s = f"（线-线 {t2t:.3f}mm/{t2t / 0.0254:.2f}mil）" if t2t is not None else ""
        lines.append(f"  - 最严铜间距（{card.get('strictest_clearance_pair')}）：{c:.3f}mm ({c / 0.0254:.2f}mil){t2t_s}")
    via = card.get("via") or {}
    if via.get("min_drill_mm") is not None and via.get("min_outer_mm") is not None:
        lines.append(
            f"  - 过孔下限：钻径 ≥ {via['min_drill_mm']:.3f}mm ({via['min_drill_mm'] / 0.0254:.1f}mil)，"
            f"外径 ≥ {via['min_outer_mm']:.3f}mm ({via['min_outer_mm'] / 0.0254:.1f}mil)"
            + (f"，孔边-孔边 ≥ {via['min_hole_to_hole_mm']:.3f}mm" if via.get("min_hole_to_hole_mm") is not None else "")
        )
    dp = card.get("differential_pair") or {}
    if dp.get("max_length_tolerance_mm") is not None:
        tol = dp["max_length_tolerance_mm"]
        sp = dp.get("min_spacing_mm")
        sp_s = f"，最小差分间距 {sp:.3f}mm ({sp / 0.0254:.1f}mil)" if sp is not None else ""
        lines.append(f"  - 差分对约束：最大等长容差 ≤ {tol:.3f}mm ({tol / 0.0254:.1f}mil){sp_s}")
    if card.get("defined_diff_pairs"):
        names = ", ".join(f"{x.get('name')}({x.get('positive')}/{x.get('negative')})" for x in card["defined_diff_pairs"])
        lines.append(f"  - 板卡已定义差分对：{names}")
    cz = card.get("copper_zone") or {}
    if cz.get("single_layer_pad_connect") == "thermal_spoke":
        lines.append("  - 铺铜连接：单层 SMD 焊盘为十字花热焊盘（密板被围挡的 SMD GND 焊盘须主动就近打地孔直下底层地平面，见 PC-11）")
    return "\n".join(lines)


def load_config(path=None, preset=None):
    if preset:
        allp = json.loads(PRESETS.read_text(encoding="utf-8"))
        if preset not in allp:
            raise KeyError(f"预设 {preset!r} 不存在。可选：{list(allp)}")
        return allp[preset], f"官方预设：{preset}"
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(d, dict) and "Spacing" not in d:
        if isinstance(d.get("config"), dict):
            d = d["config"]
        elif isinstance(d.get("cfg"), dict):
            d = d["cfg"]
    if not isinstance(d, dict) or "Spacing" not in d:
        raise KeyError("不是规则配置 JSON（缺少 Spacing 段）")
    return d, f"文件：{path}"


def run(cfg, process):
    inner_oz = process.get("inner_copper_oz")
    if inner_oz is not None and (isinstance(inner_oz, bool) or not isinstance(inner_oz, (int, float)) or float(inner_oz) <= 0.0):
        raise ValueError(f"process.inner_copper_oz 必须为正数，当前为 {inner_oz!r}")
    meas, notes = extract_measurements(cfg, process["copper_oz"], inner_oz=inner_oz)
    if isinstance(process.get("layers"), int) and process["layers"] >= 4 and inner_oz is None:
        notes.append("4层及以上板未声明 inner_copper_oz（嘉立创默认内层 0.5oz）；建议显式填写，避免外层厚铜误按同一限值校验内层线宽")
    missing_core = [k for k in ("min_track_width", "min_track_space") if k not in meas]
    rule_sets = [(sc.load_json(sc.DATA / "jlc-pcb-capabilities.json"), "pcb")]
    results, summary, code = sc.evaluate(process, meas, rule_sets, partial=True)
    # 只保留"规则值"能说明问题的规则；其余(如丝印高度)与设计规则无关，不在此处报告
    keep = set(meas)
    results = [r for r in results if r["key"] in keep]
    # 若多层板显式声明了不同于外层的 inner_copper_oz，额外对 4.1.128 内层规则按内层铜厚独立校核
    if isinstance(process.get("layers"), int) and process["layers"] >= 4 and inner_oz is not None and float(inner_oz) != float(process["copper_oz"]):
        ozk = _oz_key(process["copper_oz"])
        in_meas = {}
        try:
            track = cfg["Physics"]["Track"].get(ozk)
            if track:
                iw = _extract_track_min(track, _unit_scale(track, f"Physics.Track.{ozk}"), layer_filter="inner")
                if iw is not None:
                    in_meas["min_track_width"] = iw
        except (KeyError, TypeError, AttributeError):
            pass
        try:
            t = cfg["Spacing"]["Safe Spacing"].get(ozk)
            if t:
                itabs = _extract_spacing_tables(t, layer_filter="inner")
                if itabs:
                    isp = _min_cell_across(itabs, t["row"], "Track", "Track", _unit_scale(t, f"Spacing.Safe Spacing.{ozk}"))
                    if isp is not None:
                        in_meas["min_track_space"] = isp
        except (KeyError, TypeError, AttributeError):
            pass
        if in_meas:
            eff_in_oz = 1 if float(inner_oz) <= 1.0 else float(inner_oz)
            in_proc = {**process, "copper_oz": eff_in_oz}
            in_res, _in_sum, _in_code = sc.evaluate(in_proc, in_meas, rule_sets, partial=True)
            for r in in_res:
                if r["key"] in in_meas:
                    r_copy = dict(r)
                    r_copy["rule_id"] = r["rule_id"] + ".INNER"
                    r_copy["name"] = f"内层({inner_oz}oz) " + r["name"]
                    results.append(r_copy)
            notes.append(f"内层铜厚 {inner_oz}oz 已独立按内层规则校核（外层 {process['copper_oz']}oz 仅校核外层，不误杀内层细线）")
    if not results:
        notes.append("未能从规则配置提取到任何可对照当前工艺的规则项（BLOCKED，拒绝静默通过）")
        return results, {**summary, "total_applicable": 0, "evaluated": 0, "counts": {}, "cost_triggers": 0}, meas, notes, 2
    cnt = {}
    for r in results:
        cnt[r["status"]] = cnt.get(r["status"], 0) + 1
    if cnt.get("BLOCK"):
        code = 1
    elif missing_core:
        code = 2
        notes.append("核心线宽/安全间距规则缺失当前铜厚段（NEEDS_EVIDENCE / BLOCKED，拒绝静默通过）")
    else:
        code = 0
    evaluated = sum(v for k, v in cnt.items() if k not in ("NEEDS_EVIDENCE", "N/A"))
    summary = {**summary, "total_applicable": len(results), "evaluated": evaluated, "counts": cnt,
               "cost_triggers": sum(1 for r in results if r["flags"])}
    return results, summary, meas, notes, code


def main(argv=None):
    sc._utf8()
    ap = argparse.ArgumentParser(description="设计规则配置 vs 嘉立创工艺 的规则门禁（支持 --live 直连 EDA、--config 或 --preset）")
    ap.add_argument("--config", help="规则配置 JSON")
    ap.add_argument("--preset", help="用 data/rule-presets 里的官方预设，如 'JLCPCB Capability(Two Layers Board)'")
    ap.add_argument("--live", action="store_true", help="直接通过内置 CLI 只读拉取当前 PCB 规则配置（免去 dump-js → exec 三步）")
    ap.add_argument("--save-config", help="配合 --live 将拉取到的规则 JSON 落盘留证（默认拒绝覆盖）")
    ap.add_argument("--json-out", help="可选：输出结构化核查结果与 P3 布线硬约束速查卡 JSON")
    ap.add_argument("--overwrite", action="store_true", help="允许 --save-config / --json-out 覆盖已有文件")
    ap.add_argument("--process", help="工艺声明 JSON（layers/copper_oz 必填；--dump-js 时可省）")
    ap.add_argument("--dump-js", action="store_true", help="只打印用于导出当前规则配置的 JS（交给 cli_client exec）")
    a = ap.parse_args(argv)
    if a.dump_js:
        print(DUMP_JS)
        return 0
    if not (a.config or a.preset or a.live):
        ap.error("需要 --live、--config 或 --preset")
    if not a.process:
        ap.error("需要 --process（不猜工艺）")
    try:
        process = sc.load_json(a.process)
        diff_pairs = None
        if a.live:
            import cli_client as bc
            live_data = bc.execute(DUMP_JS)
            if not isinstance(live_data, dict):
                raise ValueError(f"CLI 返回规则配置结构异常：{type(live_data).__name__}")
            cfg = live_data.get("config") if isinstance(live_data.get("config"), dict) else live_data.get("cfg")
            if not isinstance(cfg, dict):
                raise ValueError(f"CLI 返回规则配置缺少 config/cfg 字段：{list(live_data.keys())}")
            diff_pairs = live_data.get("differentialPairs")
            if a.save_config:
                sp = Path(a.save_config)
                if sp.exists() and not a.overwrite:
                    raise ValueError(f"输出文件已存在，拒绝覆盖：{sp}（如需覆盖请传 --overwrite）")
                sp.write_text(json.dumps(live_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            label = f"在线当前规则({live_data.get('name') or '未命名'})"
        else:
            raw_top = json.loads(Path(a.config).read_text(encoding="utf-8")) if a.config else None
            if isinstance(raw_top, dict):
                diff_pairs = raw_top.get("differentialPairs")
            cfg, label = load_config(a.config, a.preset)
        for need in ("layers", "copper_oz"):
            if process.get(need) is None:
                raise ValueError(f"process 缺少必填字段 {need}（不猜工艺，请用户声明）")
        results, summary, meas, notes, code = run(cfg, process)
        rcard = extract_routing_constraints(cfg, process["copper_oz"], inner_oz=process.get("inner_copper_oz"), diff_pairs=diff_pairs)
        if a.json_out:
            outp = Path(a.json_out)
            if outp.exists() and not a.overwrite:
                raise ValueError(f"输出文件已存在，拒绝覆盖：{outp}（如需覆盖请传 --overwrite）")
            outp.parent.mkdir(parents=True, exist_ok=True)
            outp.write_text(json.dumps({
                "source": label,
                "process": process,
                "exit_code": code,
                "summary": summary,
                "measurements": meas,
                "routing_constraints": rcard,
                "results": results,
                "notes": notes,
            }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception as e:
        if type(e).__name__ == "BridgeError" or isinstance(e, (ValueError, KeyError, OSError, AttributeError, TypeError)):
            print(f"BLOCKED: {e}", file=sys.stderr)
            return 2
        raise
    print(f"规则门禁｜{label}")
    print("注意：下列“实测”是 DRC 规则里允许的最小值，不是设计实际值；DRC 通过只代表满足这些规则。")
    print(sc.render(results, summary, process, code))
    print(render_routing_constraints(rcard))
    for n in notes:
        print("  注：", n)
    print("规则里没有覆盖（需人工确认或交给 DRC/Gerber 复核）：丝印字高、丝印到焊盘、孔环、插件孔间距、阻焊桥实测")
    return code


if __name__ == "__main__":
    sys.exit(main())
