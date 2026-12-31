#!/usr/bin/env python3
"""轻量模型修复顾问（纯标准库，离线）：把守卫、DRC 与网表对账报告翻译为可执行修复选项菜单。

专为降低大模型在长报错日志中反复试错/死循环的概率设计：
自动聚合 pcb_routing_guard（audit-all/check-routing/check-overlaps/check-placement）、
drc_check、schematic_aesthetics_guard 与 sch_builder（verify-netlist）的输出 JSON，
按严重度（BLOCK → WARN）去重排序，并为每条问题生成直接可执行的 Option A / Option B 命令建议。

用法示例：
  python scripts/repair_advisor.py --pcb-audit pcb_audit.json --drc drc.json --board board.json
  python scripts/repair_advisor.py --sch-aesthetics sch_aesthetics.json --netlist-verify netlist_diff.json --json-out actions.json

退出码：0 零 BLOCK（可能含 WARN 建议）；1 存在待修复 BLOCK 行动项；2 输入非法（BLOCKED）。
"""
import argparse
import json
import math
import sys
from pathlib import Path

MIL_PER_MM = 1000 / 25.4


def _utf8():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass


def _load_json(path):
    def unique(items):
        result = {}
        for k,v in items:
            if k in result:
                raise ValueError("报告重复键 " + k)
            result[k] = v
        return result
    obj = json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    if not isinstance(obj, dict) or not obj:
        raise ValueError(f"{path} 不是非空报告")
    return obj


def _write_json(path, obj, overwrite=False):
    p = Path(path)
    if p.exists() and not overwrite:
        raise ValueError(f"输出文件已存在，拒绝覆盖：{p}（如需覆盖请传 --overwrite）")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _nearest_comp(x, y, board):
    if not board or x is None or y is None:
        return None
    best_ref, best_d = None, float("inf")
    for c in board.get("components") or []:
        cx, cy = c.get("x"), c.get("y")
        if cx is None or cy is None:
            continue
        d = math.hypot(float(cx) - float(x), float(cy) - float(y))
        if d < best_d:
            best_d = d
            best_ref = c.get("ref")
    if best_ref and best_d <= 400:
        return f"{best_ref}({best_d / MIL_PER_MM:.2f}mm)"
    return None


def _advise_pcb_code(code, item, board=None):
    net = item.get("net") or item.get("ref") or ""
    if code == "PCB.ROUTE.PAD_SIDE_EXIT":
        return ["核对实料端头、安装面与旋转，确认板坐标方向 " + "/".join(item.get("expected") or []) + "。从端头中心直出再转弯",
                "若出口受阻，移动允许调整的邻件或换通道，重读焊盘后重算。不要改约束迁就旧线"]
    if code == "PCB.ROUTE.BODY_KEEPOUT":
        return ["固定禁区及适用层，按实际线宽和孔环找冲突对象，优先移开无关线或换通道",
                "检查两端、本层和背面。不能缩小禁区或仅靠换层绕过跨层禁令"]
    if code == "PCB.ROUTE.BODY_REVIEW":
        return ["先用实料图和同版封装核实外框内实际本体、必要接脚与禁走层。疑点消除前不写板"]
    if code in ("PCB.ROUTE.ACUTE_ANGLE", "PCB.ROUTE.RIGHT_ANGLE", "PCB.ROUTE.NON_45_ANGLE"):
        return ["在副本固定原端点、线宽和层，试改局部拐角。先查是否为射频或特殊扇出，不得直接删线或叠画"]
    if code == "PCB.ROUTE.DANGLING_STUB":
        return ["沿同网追到焊盘、孔或实铜，确认是否为测试点、预留或有意分支。保持锁定对象不变",
                "只在确认废弃且允许改动后试清理，重查端点和飞线"]
    if code in ("PCB.PLACE.COMPONENT_OVERLAP", "PCB.PLACE.PAD_OVERLAP", "PCB.PLACE.OUT_OF_BOARD"):
        return [
            "选项A（推荐）：运行 `python scripts/pcb_placer.py solve --board board.json --rules placement-rules.json --candidates 5` 自动消除全部重叠与越界",
            "选项B：仅针对冲突器件微调坐标并跑 `pcb_routing_guard.py check-overlaps` 确认 0 BLOCK 后再画线",
        ]
    if code in ("PCB.ROUTE.VIA_NO_RETURN_GND", "PCB.ROUTE.REF_PLANE_CUT"):
        return ["先查参考域、相邻实铜和最长缺口。试移开对层普通线或取消换层",
                "确需换层时按叠层和器件要求设计返回路径，禁止跨隔离域补孔"]
    if code == "PCB.ROUTE.PAD_CORNER_EXIT":
        return [
            "选项A（推荐）：用 `hw_calc.py route-path` 或 `pcb_router.py` 从贴片焊盘边正中轴向直出后再转 45°",
        ]
    return [f"选项A：定位对象 {net or item.get('id') or ''}，按规则 {code} 修复后跑对应守卫 `--baseline` 增量复验"]


def _advise_sch_code(code, item):
    if code == "SCH.AESTH.COMP_OVERLAP":
        return [
            "选项A（推荐）：运行 `python scripts/sch_builder.py plan-layout --intent layout_intent.json --pins sch_pins.json` 重新生成零重叠模块布局",
            "选项B：调用 `python scripts/sch_builder.py move-cluster --pins sch_pins.json --refs <模块器件> --dx <偏移> --dy <偏移>` 整簇平移（防拉断线）",
        ]
    if code in ("SCH.AESTH.WIRE_THROUGH_BODY", "SCH.AESTH.NON_ORTHOGONAL_WIRE", "SCH.AESTH.FOUR_WAY_JUNCTION"):
        return [
            "先在副本核对真实引脚，再移动允许调整的外围件腾出正交通道。保留关键直连",
            "按独立声明核对本批，复查原有导线组与交叉点，勿直接叠画",
        ]
    if code == "SCH.AESTH.EMPTY_OR_ORPHAN_NETLABEL":
        return [
            "选项A（推荐）：删除悬空孤立标签，并经 `sch_builder.py route-connections` 精准吸附到真实引脚外延端点",
        ]
    if code in ("SCH.AESTH.ATTR_OVERLAP", "SCH.AESTH.ATTR_ORIENTATION", "SCH.AESTH.NETFLAG_ORIENTATION"):
        return [
            "选项A（推荐）：统一旋转角为 0° 水平正向，将位号/参数移至器件无导线空白侧，电源旗朝上、地旗朝下",
        ]
    return [f"选项A：修复原理图缺陷 {code} 后重跑 `schematic_aesthetics_guard.py --baseline` 确认零新增"]


def _findings(doc, label, gaps, sch=False):
    """展开原生 reports/gates 和 pages，保留页身份。校验汇总与明细。"""
    if not isinstance(doc, dict) or not doc:
        raise ValueError(f"{label} 报告为空或格式错误")
    if "trials" in doc:
        raise ValueError("试排候选不是整板检查，请读取 trials[].state 并对实际快照执行 check-routing")
    rows = []
    recognized = False
    if sch and "pages" in doc:
        if not isinstance(doc["pages"], list) or not doc["pages"]:
            raise ValueError("原理图 pages 缺少逐页证据")
        for i, page in enumerate(doc["pages"]):
            rows.extend(_findings(page, f"{label}[{i+1}]", gaps, True))
        recognized = True
    if not sch:
        parts = {}
        for key in ("reports", "checks", "sections", "results"):
            if key not in doc or (key == "results" and isinstance(doc[key], list)):
                continue
            sub = doc[key]
            if not isinstance(sub, dict) or not sub:
                raise ValueError(f"{label}.{key} 缺少子报告")
            for name, part in sub.items():
                if name in parts:
                    raise ValueError(f"重复子报告 {name}")
                items = _findings(part, name, gaps)
                parts[name] = items
                rows.extend(items)
            recognized = True
        gates = doc.get("gates", {})
        if not isinstance(gates, dict):
            raise ValueError("gates 不是对象")
        for name, gate in gates.items():
            state = gate.get("status")
            if state == "SKIPPED" and name not in parts and not gate.get("blocks"):
                gaps.append(f"{name} 未检查（{gate.get('summary') or '缺输入'}）。按本次目标补证或说明不适用")
                continue
            if name not in parts:
                raise ValueError(f"{name} 有汇总无明细，请重取同版 audit-all")
            _check_totals(gate, parts[name], name, gate=True)
        scope = doc.get("escape_scope", doc.get("scope"))
        if isinstance(scope, dict) and "direction_pads" in scope:
            a, b = scope["direction_pads"], scope["smd_pads"]
            if not (type(a) is int and type(b) is int and 0 <= a <= b):
                raise ValueError("出线覆盖计数无效")
            if not b or a < b:
                gaps.append(f"出线方向仅覆盖 {a}/{b} 个贴片焊盘。核实未覆盖的封装、旋转和端头方向，必要时标 exit_dir")
            if not scope.get("confirmed_zones"):
                gaps.append("无已确认的本体禁走区。核实实际本体、禁走层和必要的接脚，不能据此判定无穿线")
            if scope.get("centerline_only"):
                gaps.append(f"{scope['centerline_only']} 个图元只查了中心。回读线宽与孔外径后重验铜边")
        if doc.get("missing_bbox_count"):
            gaps.append(f"{label} 缺少 {doc['missing_bbox_count']} 个器件包络，补取后复验")
    for key in ("findings", "issues", "violations", "blocks", "warnings"):
        if key not in doc:
            continue
        if not isinstance(doc[key], list):
            raise ValueError(f"{label}.{key} 应为数组")
        recognized = True
        for item in doc[key]:
            if not isinstance(item, dict) or not item:
                raise ValueError(f"{label}.{key} 缺少具体缺陷")
            sev = str(item.get("severity", "WARN" if key=="warnings" else "BLOCK")).upper()
            if sev not in ("WARN", "BLOCK") or (key in ("blocks","violations") and sev != "BLOCK"):
                raise ValueError(f"{label} 严重度无效或冲突 {sev}")
            source = str(doc.get("page_uuid") or doc.get("page") or label) if sch else label
            rows.append((source, sev, item))
    if not recognized:
        raise ValueError(f"{label} 没有可识别的检查明细，请核对输入类型")
    _check_totals(doc, rows, label)
    return rows


def _check_totals(doc, rows, label, gate=False):
    blocks = sum(sev=="BLOCK" for _,sev,_ in rows)
    warns = len(rows)-blocks
    counts = doc if gate else doc.get("counts", {})
    for obj, key, expected in ((doc,"block_count",blocks), (doc,"violation_count",blocks),
                               (doc,"total_blocks",blocks), (doc,"total_warns",warns),
                               (doc,"warning_count",warns), (counts,"blocks",blocks),
                               (counts,"warnings" if gate else "warns",warns)):
        if key in obj and (type(obj[key]) is not int or obj[key] != expected):
            raise ValueError(f"{label}.{key} 与明细不一致，请补同版完整报告")
    state = doc.get("overall", doc.get("status"))
    if state is not None:
        if state not in ("PASS","PASS_WITH_WARN","BLOCK") or (state=="BLOCK") != bool(blocks):
            raise ValueError(f"{label} 状态 {state} 与明细不一致或无法判读")
        if state == "PASS_WITH_WARN" and not warns:
            raise ValueError(f"{label} 有告警但未给明细")


def _step(action):
    code, src = action["code"], action["source"]
    if src == "netlist_verify":
        return 0, "核预期脚组、实料和跨页去向，先定位断点或误并点。不要把实际错网抄成预期", "重读完整网表，复验同网、禁并组、ERC 和 PCB 同步差异"
    if code.startswith("PCB.MECH."):
        return 1, "回查冻结基线与本版孔槽、锁定对象，先排除选错板或版本漂移", "复验机械基线和冻结区"
    if src == "pcb_drc":
        return 2, action["options"][0], "同版重铺后复跑原生 DRC、飞线和受影响邻网"
    if src == "sch_aesthetics":
        return 5, action["options"][0], "重读本页和跨页引脚，比较网表并重跑版面检查"
    if src == "jlc_dfm":
        return 4, "按分工交原执行者定位具体制造项，保留原始报告", "按分工复核同版制造报告"
    return 3, action["options"][0], "回读本版，复查目标及邻网、原生 DRC 和冻结区，涉及回流时核实重铺铜"



def build_repair_plan(pcb_audit=None, drc=None, sch_aesthetics=None, netlist_verify=None, dfm=None, board=None, max_items=30):
    if max_items < 1:
        raise ValueError("max-items 须为正数")
    if all(x is None for x in (netlist_verify, pcb_audit, drc, sch_aesthetics, dfm)):
        raise ValueError("缺少检查报告")
    actions, gaps = [], []
    seen = set()

    def push(source, severity, code, target, problem, options):
        sig = (source, severity, code, str(target), str(problem))
        if sig in seen:
            return
        seen.add(sig)
        actions.append({
            "source": source,
            "severity": severity,
            "code": code,
            "target": target,
            "problem": problem,
            "options": options,
        })

    # 1) Golden Netlist 对账报告（最高优先级：断线/串网必须先修）
    if netlist_verify is not None:
        if not isinstance(netlist_verify, dict) or not isinstance(netlist_verify.get("findings"), list):
            raise ValueError("需要 verify-netlist 报告")
        rows = _findings(netlist_verify, "netlist_verify", gaps, True)
        _check_totals(netlist_verify.get("summary", {}), rows, "netlist_verify.summary")
        for _, sev, f in rows:
            code = str(f.get("code") or "SCH.NET.DIFF")
            net = str(f.get("net") or "")
            opt = ["按独立预期逐脚核对同网与禁并组，定位错接、孤立或漏接的具体端点"]
            if f.get("suggested_action"):
                opt.append(f["suggested_action"])
            push("netlist_verify", sev, code, net, str(f.get("detail") or ""), opt)

    # 2) 原生 PCB DRC 报告
    if drc is not None:
        if not isinstance(drc, dict) or drc.get("drcErr") or not isinstance(drc.get("errs"), list):
            raise ValueError("原生 DRC 报告未取到 errs 明细")
        if sum(int(c.get("count") or 0) for c in drc.get("cats", [])) > len(drc["errs"]):
            raise ValueError("DRC 明细少于分类统计，重取原始报告")
        if any(not isinstance(e, dict) or not e.get("errorType") for e in drc["errs"]):
            raise ValueError("DRC 缺少错误类型")
        for e in drc.get("errs") or []:
            cat = str(e.get("category") or "DRC")
            etype = str(e.get("errorType") or cat)
            net = str(e.get("net") or "")
            near = _nearest_comp(e.get("x"), e.get("y"), board)
            loc = f"({e.get('x')}, {e.get('y')})" + (f" 近 {near}" if near else "")
            if "connection" in cat.lower() or "unrouted" in etype.lower():
                opts = ["先核对预期脚组、端点、过孔和重铺实铜，定位真实断点后再局部补线，勿整网叠画"]
            else:
                opts = [f"核对 {loc} 两个冲突图元、网络和实际规则。保持规则不变，试移开可动对象"]
            push("pcb_drc", "BLOCK", f"DRC.{etype}", net or loc, f"{cat}: {etype} @ {loc}", opts)

    if pcb_audit is not None:
        for source, sev, item in _findings(pcb_audit, "pcb_guard", gaps):
            code = str(item.get("code") or item.get("rule") or item.get("kind") or "PCB.GUARD")
            target = " ".join(str(item[k]) for k in ("net","ref","id","track_id") if item.get(k))
            if item.get("x") is not None and item.get("y") is not None:
                target += f" @({item['x']},{item['y']}) L{item.get('layer','?')}"
            msg = str(item.get("message") or item.get("detail") or item.get("reason") or code)
            push("pcb_guard", sev, code, target or source, msg, _advise_pcb_code(code, item, board))
    if sch_aesthetics is not None:
        for page, sev, item in _findings(sch_aesthetics, "sch_aesthetics", gaps, True):
            code = str(item.get("code") or item.get("rule") or "SCH.AESTH")
            target = (page + " " + str(item.get("ref") or item.get("id") or "")).strip()
            msg = str(item.get("message") or item.get("detail") or code)
            push("sch_aesthetics", sev, code, target, msg, _advise_sch_code(code, item))

    # 4.5) 嘉立创 DFM 摘要报告（jlc_dfm_check.py --json-out）
    if isinstance(dfm, dict):
        dfm_src = str(dfm.get("dfm_source") or "<dfm.zip>")
        for it in dfm.get("core_red_items") or []:
            cat = str(it.get("category") or "dfm")
            title = str(it.get("title") or cat)
            ex = it.get("worst_example") or {}
            eda = ex.get("eda_nearest") or {}
            net = str(eda.get("net") or "")
            coord = eda.get("eda_coord_mil") or ex.get("coord_mil")
            target = net or str(eda.get("designator") or title)
            loc_s = f"EDA{tuple(coord)}" if eda.get("eda_coord_mil") else (f"DFM{tuple(coord)}" if coord else "")
            if eda.get("track"):
                loc_s += f" line={eda['track'].get('track_id')}"
            if eda.get("via"):
                loc_s += f" via={eda['via'].get('via_id')}"
            msg = f"{title}: 总数 {it.get('total_count')}，最小实测 {it.get('min_val_mil')}mil ({it.get('min_val_mm')}mm) @ {loc_s}".strip()
            opts = [
                f"选项A（一步展开全量明细，严禁手写脚本解析 Gerber）：运行 `jlc_dfm_check.py inspect \"{dfm_src}\" --board-json board.json --category {cat} --severity RED` 获取全部红项的 EDA 坐标、track_id 与自动诊断（标注 POUR_OUTLINE_FP 的覆铜描边误报直接跳过豁免）",
                f"选项B（修复与复验）：单批只修本类别真实缺陷（如 `pcb_router.py route --board board.json --nets {net or '<NET>'} --ripup`）后重跑 `drc_check.py` 与 `jlc_dfm_check.py`",
            ]
            if it.get("note"):
                opts.append(f"选项C（官方提示）：{it['note']}")
            push("jlc_dfm", "BLOCK", f"DFM.{cat}", target, msg, opts)
        for it in dfm.get("warn_items") or []:
            cat = str(it.get("category") or "")
            if cat not in ("acute_line", "line_stub", "via_stub", "hole_on_pad"):
                continue
            vip_bd = it.get("via_in_pad_breakdown") or {}
            if cat == "hole_on_pad" and vip_bd.get("high_risk_sampled", 0) <= 0:
                continue
            title = str(it.get("title") or cat)
            ex = it.get("worst_example") or {}
            eda = ex.get("eda_nearest") or {}
            coord = eda.get("eda_coord_mil") or ex.get("coord_mil")
            loc_s = f"EDA{tuple(coord)}" if eda.get("eda_coord_mil") else (f"DFM{tuple(coord)}" if coord else "")
            if eda.get("track"):
                loc_s += f" line={eda['track'].get('track_id')}"
            if eda.get("via"):
                loc_s += f" via={eda['via'].get('via_id')}"
            cnt_s = f"{it.get('unique_coord_count')} 唯一点/{it.get('total_count')} 条" if it.get("unique_coord_count") and it["unique_coord_count"] < it.get("total_count", 0) else f"{it.get('total_count')} 处"
            msg = f"{title}: {cnt_s} @ {loc_s}".strip()
            if cat == "hole_on_pad":
                msg += f"（采样高危普通贴片 {vip_bd.get('high_risk_sampled', 0)} 处/细脚打穿 {vip_bd.get('fine_pitch_pierced_sampled', 0)} 处，合法 EPAD {vip_bd.get('epad_thermal_via_sampled', 0)} 处）"
                opts = [
                    f"选项A（高危优先修复）：运行 `jlc_dfm_check.py inspect \"{dfm_src}\" --board-json board.json --category hole_on_pad`，优先将标注 `FINE_PITCH_PAD_PIERCED` 与 `NORMAL_SMD_VIA_IN_PAD` 的过孔拉出焊盘外侧 10~15mil 扇出（防 2/4 层常规板回流吸锡立碑/虚焊）",
                    "选项B（合法豁免）：标注 `EPAD_THERMAL_VIA` 的大面积散热/接地焊盘过孔阵严禁删除，确认钢网分格开窗或树脂塞孔工艺后登记 `--waivers`",
                ]
            elif cat == "via_stub":
                opts = [
                    "选项A（优先核实意图）：无连接过孔常为合法的 GND 缝合孔/EPAD 散热孔/屏蔽孔/测试孔，绝不可为清零告警而盲目删除；确认属合法设计请登记至 `--waivers` 豁免",
                    "选项B：仅当 100% 确认为未锁定废弃孤孔且删后不断网时才清理",
                ]
            elif cat == "line_stub":
                opts = [
                    f"选项A（一步展开全量残线诊断）：运行 `jlc_dfm_check.py inspect \"{dfm_src}\" --board-json board.json --category line_stub`，仅删除标注 `TRUE_DEAD_END_STUB`/`ISOLATED_STUB` 且确认非 RF/测试用途的残线，随后重跑 `drc_check.py` 确认 0 错误",
                ]
            else:
                opts = ["选项A：将锐角拐点改为 45°/135° 钝角过渡后重跑 `drc_check.py`（若在密扇出区改线会影响间距/等长，可按官方说明登记豁免）"]
            push("jlc_dfm", "WARN", f"DFM.{cat}", str(eda.get("net") or title), msg, opts)

    # BLOCK 排在最前，同级按来源固定排序
    sev_rank = {"BLOCK": 0, "WARN": 1}
    actions.sort(key=lambda a: (sev_rank.get(a["severity"], 9), _step(a)[0], a["code"], a["target"]))

    blocks = [a for a in actions if a["severity"] == "BLOCK"]
    warns = [a for a in actions if a["severity"] == "WARN"]
    trimmed = actions[:max_items]
    focus = None
    if trimmed:
        a = trimmed[0]
        _, first, recheck = _step(a)
        focus = dict(code=a["code"], target=a["target"], problem=a["problem"], first=first, recheck=recheck)
    elif gaps:
        focus = dict(code="REVIEW_SCOPE", target="检查范围", problem=gaps[0],
                     first="按任务补取缺失证据或标明不适用", recheck="在同一版本重新检查相关项")

    return {
        "schema_version": 1,
        "status": "PASS" if not blocks else "BLOCK",
        "summary": {
            "total_actions": len(actions),
            "shown_actions": len(trimmed),
            "block_count": len(blocks),
            "warn_count": len(warns),
        },
        "focus": focus,
        "unverified": list(dict.fromkeys(gaps)),
        "actions": trimmed,
    }


def main(argv=None):
    _utf8()
    ap = argparse.ArgumentParser(description="轻量模型修复顾问：把守卫/DRC/网表报告翻译为结构化可执行修复选项菜单")
    ap.add_argument("--pcb-audit", help="pcb_routing_guard.py --json-out 输出 JSON")
    ap.add_argument("--drc", help="drc_check.py --json-out 输出 JSON")
    ap.add_argument("--sch-aesthetics", help="schematic_aesthetics_guard.py --json-out 输出 JSON")
    ap.add_argument("--netlist-verify", help="sch_builder.py verify-netlist --json-out 输出 JSON")
    ap.add_argument("--dfm", help="jlc_dfm_check.py --json-out 输出 JSON")
    ap.add_argument("--board", help="可选：board.json（用于将 DRC 坐标反查至最近器件）")
    ap.add_argument("--max-items", type=int, default=30, help="最多输出多少条行动项（默认 30）")
    ap.add_argument("--json-out", help="行动菜单 JSON 输出路径")
    ap.add_argument("--overwrite", action="store_true")
    a = ap.parse_args(argv)

    if not any([a.pcb_audit, a.drc, a.sch_aesthetics, a.netlist_verify, a.dfm]):
        print("BLOCKED: 至少提供一个输入报告（--pcb-audit / --drc / --sch-aesthetics / --netlist-verify / --dfm）", file=sys.stderr)
        return 2
    try:
        plan = build_repair_plan(
            pcb_audit=_load_json(a.pcb_audit) if a.pcb_audit else None,
            drc=_load_json(a.drc) if a.drc else None,
            sch_aesthetics=_load_json(a.sch_aesthetics) if a.sch_aesthetics else None,
            netlist_verify=_load_json(a.netlist_verify) if a.netlist_verify else None,
            dfm=_load_json(a.dfm) if a.dfm else None,
            board=_load_json(a.board) if a.board else None,
            max_items=a.max_items,
        )
        if a.json_out:
            _write_json(a.json_out, plan, overwrite=a.overwrite)
        s = plan["summary"]
        print(f"修复行动菜单｜状态 {plan['status']}｜BLOCK {s['block_count']}｜WARN {s['warn_count']}（展示 {s['shown_actions']}/{s['total_actions']}）")
        if plan["focus"]:
            f = plan["focus"]
            print(f"优先处理 {f['target']} {f['code']}｜{f['first']}｜复验 {f['recheck']}")
        for gap in plan["unverified"]:
            print("  [未核实]", gap)
        print("状态只统计已解析的阻断项，不代表整板通过。")
        for idx, act in enumerate(plan["actions"], 1):
            print(f"  {idx}. [{act['severity']}] {act['code']} ({act['target']}) — {act['problem']}")
            for opt in act["options"]:
                print(f"     · {opt}")
        return 0 if plan["status"] == "PASS" else 1
    except (ValueError, KeyError, TypeError, OSError, AttributeError, OverflowError) as e:
        print(f"BLOCKED: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
