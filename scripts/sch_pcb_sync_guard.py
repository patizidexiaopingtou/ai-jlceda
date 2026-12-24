#!/usr/bin/env python3
"""原理图 ↔ PCB 全维度同步守卫（只读，纯内置 CLI + 离线 JSON）。

解决两大高发工程事故：
1. 防“漏导入”：仅靠原生 PCB DRC 的 Netlist Error 只报笼统计数且不检 Value/MPN/C 编号/BOM 属性失配；
   本脚本逐项对账器件增删、Unique ID、Footprint、Device、Value、Manufacturer Part、Supplier Part(C编号)、
   Add into BOM、全引脚网络拓扑、铜层图元孤网及原生 Netlist Error。
2. 防“反向毁板导入”（SC-17）：若原理图自身存在悬空引脚/悬空导线 ERC（CHECKFLOATPIN/SHOWFLOATING/SHOWDANDLING），
   直接输出 DO_NOT_IMPORT_TO_PCB 硬阻断，严禁盲目调用 importChanges(undefined, true) 清空已有 PCB 正常网络。

退出码（统一规范）：
  0 = SYNC_OK（无硬阻断）
  1 = BLOCK（存在未同步项或原理图悬空 ERC，须按 recommended_action 处理）
  2 = BLOCKED（CLI 异常 / 缺关联原理图或 PCB / 输入非法）
"""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cli_client as bc  # noqa: E402

FLOAT_ERC_RULES = {"CHECKFLOATPIN", "SHOWFLOATING", "SHOWDANDLING", "SHOWDANGLING"}

LIVE_COLLECT_JS = r"""
const orig = await eda.dmt_SelectControl.getCurrentDocumentInfo();
const boards = (eda.dmt_Board && eda.dmt_Board.getAllBoardsInfo) ? ((await eda.dmt_Board.getAllBoardsInfo()) || []) : [];
const targetBoards = __BOARD_NAMES__;
const checkAll = __CHECK_ALL__;

const openDoc = async (uuid) => {
  const tabId = await eda.dmt_EditorControl.openDocument(uuid);
  if (tabId && eda.dmt_EditorControl.waitForDocumentReady) {
    await eda.dmt_EditorControl.waitForDocumentReady(tabId, 30000);
  }
  if (tabId && eda.dmt_EditorControl.activateDocument) {
    try { await eda.dmt_EditorControl.activateDocument(tabId); } catch (e) {}
  }
  return tabId;
};
const gv = (o, g, p) => { try { if (typeof o[g] === 'function') return o[g](); } catch (e) {} return o[p]; };

let selected = [];
if (checkAll) {
  selected = boards.filter(b => b && b.schematic && b.pcb && Array.isArray(b.schematic.page) && b.schematic.page.length > 0);
} else if (Array.isArray(targetBoards) && targetBoards.length > 0) {
  for (const tb of targetBoards) {
    const b = boards.find(x => x && (x.name === tb || x.uuid === tb
      || (x.pcb && (x.pcb.name === tb || x.pcb.uuid === tb))
      || (x.schematic && (x.schematic.name === tb || x.schematic.uuid === tb))));
    if (!b) throw new Error('未找到目标板卡：' + tb);
    if (!selected.includes(b)) selected.push(b);
  }
} else {
  const curUuid = orig && orig.uuid;
  const b = boards.find(x => x && (
    (x.pcb && x.pcb.uuid === curUuid)
    || (x.schematic && Array.isArray(x.schematic.page) && x.schematic.page.some(pg => pg.uuid === curUuid))
  )) || (boards.length === 1 ? boards[0] : null);
  if (!b) throw new Error('当前文档未匹配到单板，请打开目标原理图/PCB 或传 --board <板名>');
  selected = [b];
}

const results = [];
try {
  for (const b of selected) {
    if (!b.schematic || !b.pcb) {
      results.push({ board: b.name || '', error: '缺少关联原理图或 PCB' });
      continue;
    }
    const pages = b.schematic.page || [];
    const rec = {
      board: b.name || '',
      schematicName: b.schematic.name || '',
      pcbName: b.pcb.name || '',
      schPages: [],
      schNetlist: null,
      schErc: null,
      pcbNetlist: null,
      pcbComponents: [],
      pcbNetUsage: { pad: {}, line: {}, via: {}, pour: {}, fill: {} },
      pcbDrcCats: [],
    };
    for (const pg of pages) {
      await openDoc(pg.uuid);
      const comps = (await eda.sch_PrimitiveComponent.getAll()) || [];
      const parts = [];
      for (const c of comps) {
        if (gv(c, 'getState_ComponentType', 'componentType') !== 'part') continue;
        parts.push({
          designator: gv(c, 'getState_Designator', 'designator') || '',
          uniqueId: gv(c, 'getState_UniqueId', 'uniqueId') || '',
          addIntoBom: !!gv(c, 'getState_AddIntoBom', 'addIntoBom'),
          addIntoPcb: !!gv(c, 'getState_AddIntoPcb', 'addIntoPcb'),
        });
      }
      rec.schPages.push({ page: pg.name, uuid: pg.uuid, parts });
    }
    try { rec.schNetlist = await eda.sch_Netlist.getNetlist(); } catch (e) { rec.schNetlist = { error: String(e) }; }
    try { rec.schErc = await eda.sch_Drc.check(false, false, true); } catch (e) { rec.schErc = { error: String(e) }; }

    await openDoc(b.pcb.uuid);
    try {
      if (eda.pcb_Net && eda.pcb_Net.getNetlist) rec.pcbNetlist = await eda.pcb_Net.getNetlist();
    } catch (e) { rec.pcbNetlist = { error: String(e) }; }

    const pComps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
    for (const c of pComps) {
      rec.pcbComponents.push({
        designator: gv(c, 'getState_Designator', 'designator') || '',
        uniqueId: gv(c, 'getState_UniqueId', 'uniqueId') || '',
      });
    }
    const inc = (bucket, net) => { const k = String(net || ''); if (k) bucket[k] = (bucket[k] || 0) + 1; };
    for (const p of ((await eda.pcb_PrimitivePad.getAll()) || [])) inc(rec.pcbNetUsage.pad, gv(p, 'getState_Net', 'net'));
    for (const l of ((await eda.pcb_PrimitiveLine.getAll()) || [])) {
      const layer = gv(l, 'getState_Layer', 'layer');
      if (layer === 1 || layer === 2 || (layer >= 15 && layer <= 44)) inc(rec.pcbNetUsage.line, gv(l, 'getState_Net', 'net'));
    }
    for (const v of ((await eda.pcb_PrimitiveVia.getAll()) || [])) inc(rec.pcbNetUsage.via, gv(v, 'getState_Net', 'net'));
    if (eda.pcb_PrimitivePour && eda.pcb_PrimitivePour.getAll) {
      for (const p of ((await eda.pcb_PrimitivePour.getAll()) || [])) inc(rec.pcbNetUsage.pour, gv(p, 'getState_Net', 'net'));
    }
    if (eda.pcb_PrimitiveFill && eda.pcb_PrimitiveFill.getAll) {
      for (const f of ((await eda.pcb_PrimitiveFill.getAll()) || [])) {
        const layer = gv(f, 'getState_Layer', 'layer');
        if (layer === 1 || layer === 2 || (layer >= 15 && layer <= 44)) inc(rec.pcbNetUsage.fill, gv(f, 'getState_Net', 'net'));
      }
    }
    const drc = await eda.pcb_Drc.check(true, false, true);
    if (Array.isArray(drc)) {
      rec.pcbDrcCats = drc.map(c => ({ name: c.name, count: c.count }));
    } else {
      rec.pcbDrcCats = { error: 'pcb_Drc.check 未返回数组' };
    }
    results.push(rec);
  }
} finally {
  if (orig && orig.uuid) {
    try { await openDoc(orig.uuid); } catch (e) {}
  }
}
return { ok: true, results };
"""


def _parse_netlist_obj(obj):
    if isinstance(obj, str):
        obj = json.loads(obj)
    if not isinstance(obj, dict) or "components" not in obj:
        return None
    comps = obj.get("components") or {}
    by_des = {}
    for gid, c in comps.items():
        pr = c.get("props") or {}
        des = str(pr.get("Designator") or gid)
        uid = str(pr.get("Unique ID") or gid)
        pins = {}
        for pnum, pi in (c.get("pinInfoMap") or {}).items():
            pins[str(pnum)] = {
                "net": str(pi.get("net") or ""),
                "name": str(pi.get("name") or ""),
            }
        by_des[des] = {"gid": gid, "uid": uid, "des": des, "props": pr, "pins": pins}
    return {"by_des": by_des, "count": len(by_des)}


def series_channel(netlist, start, through, end):
    """Trace ordered, user-verified passive pin pairs in a schematic netlist."""
    parsed = _parse_netlist_obj(netlist)
    raw = json.loads(netlist) if isinstance(netlist, str) else netlist
    if not parsed or parsed["count"] != len(raw["components"]):
        raise ValueError("需要位号唯一的原理图网表")
    def pin(ref, number):
        n = parsed["by_des"].get(ref, {}).get("pins", {}).get(str(number), {}).get("net")
        if not n:
            raise ValueError(f"缺少引脚或未连网 {ref}.{number}")
        return n
    nets = [pin(*start)]
    for ref, a, b in through:
        if pin(ref, a) != nets[-1]:
            raise ValueError(f"{ref}.{a} 与上一段不连续")
        n = pin(ref, b)
        if n in nets:
            raise ValueError(f"{ref}.{b} 回到已访问网络")
        nets.append(n)
    if pin(*end) != nets[-1]:
        raise ValueError("终点与最后一段不连续")
    return nets





def compare_schematic_revisions(before, after):
    """Compare two schNetlist objects or JSON strings. Keep missing pins distinct from NC."""
    def unpack(data):
        raw = json.loads(data) if isinstance(data, str) else data
        parsed = _parse_netlist_obj(raw)
        if not parsed or not parsed["count"] or parsed["count"] != len(raw["components"]):
            raise ValueError("网表为空或位号重复，无法进行逐引脚比较")
        return parsed["by_des"]
    old, new = unpack(before), unpack(after)
    keys = ("Unique ID", "Device", "Symbol", "Footprint", "Value", "Manufacturer Part",
            "Supplier Part", "Add into BOM", "Convert to PCB")
    result = {"added": sorted(new.keys() - old.keys()), "removed": sorted(old.keys() - new.keys()),
              "pin_changes": [], "property_changes": [], "pins_checked": 0}
    for ref in sorted(old.keys() & new.keys()):
        a, b = old[ref], new[ref]
        for key in keys:
            x, y = a["props"].get(key), b["props"].get(key)
            if x != y:
                result["property_changes"].append([ref, key, x, y])
        for pin in sorted(a["pins"].keys() | b["pins"].keys()):
            x, y = a["pins"].get(pin), b["pins"].get(pin)
            result["pins_checked"] += 1
            if x != y:
                result["pin_changes"].append([ref, pin, x, y])
    return result


def _match_pcb_netlist(pnl, pcb_components):
    """兼容 SC-16：pcb_Net.getNetlist() 在多 PCB 工程中可能返回数组，按画布器件位号精确匹配当前板。"""
    canvas_des = {str(c.get("designator") or "") for c in (pcb_components or []) if c.get("designator")}
    cands = []
    items = pnl if isinstance(pnl, list) else ([pnl] if pnl is not None else [])
    for idx, item in enumerate(items):
        try:
            parsed = _parse_netlist_obj(item)
        except Exception:
            parsed = None
        if not parsed:
            continue
        nl_des = set(parsed["by_des"].keys())
        score = len(nl_des & canvas_des) - len(nl_des ^ canvas_des) if canvas_des else 0
        cands.append((score, idx, parsed))
    if not cands:
        return None
    cands.sort(key=lambda x: x[0], reverse=True)
    if len(cands) > 1 and cands[0][0] == cands[1][0]:
        # 同位号兄弟板优先用唯一 ID，仍歧义时不能按数组顺序选择。
        uid = {str(c["designator"]): str(c["uniqueId"]) for c in (pcb_components or [])
               if c.get("designator") and c.get("uniqueId")}
        tied = [p for score, _, p in cands if score == cands[0][0]]
        matches = [p for p in tied if uid and all(p["by_des"].get(k, {}).get("uid") == v for k,v in uid.items())]
        if len(matches) != 1:
            return None
        return matches[0]
    return cands[0][2]


def _is_auto_net(net_name):
    return bool(net_name) and str(net_name).startswith("$")


def _erc_float_fingerprints(erc_list):
    """提取悬空类 ERC 条目指纹集合（兼容原板历史 NC 脚基线差分）。"""
    fps = set()
    if not isinstance(erc_list, list):
        return fps
    for item in erc_list:
        if not isinstance(item, dict):
            continue
        rule = str(item.get("rule") or "").upper()
        if rule not in FLOAT_ERC_RULES:
            continue
        prims = item.get("primitives")
        if isinstance(prims, list) and prims:
            for pr in prims:
                if isinstance(pr, dict):
                    fps.add((rule, str(pr.get("sheet") or ""), str(pr.get("designator") or ""), str(pr.get("name") or ""), str(pr.get("primitiveId") or "")))
        else:
            fps.add((rule, "", "", str(item.get("net") or ""), ""))
    return fps


def evaluate_board_sync(rec, baseline_erc=None):
    """离线评估单板的原理图 ↔ PCB 同步状态，返回结构化报告 dict。"""
    board = rec.get("board") or ""
    pcb_name = rec.get("pcbName") or ""
    if rec.get("error"):
        return {
            "board": board,
            "pcb": pcb_name,
            "status": "BLOCKED",
            "recommended_action": "FIX_INPUT_OR_ASSOCIATION",
            "reason": rec["error"],
            "blocks": [{"code": "SYNC.MISSING_DOC", "detail": rec["error"]}],
            "warns": [],
        }

    sch_nl = _parse_netlist_obj(rec.get("schNetlist"))
    pcb_nl = _match_pcb_netlist(rec.get("pcbNetlist"), rec.get("pcbComponents"))
    if not sch_nl or not pcb_nl:
        return {
            "board": board,
            "pcb": pcb_name,
            "status": "BLOCKED",
            "recommended_action": "FIX_INPUT_OR_ASSOCIATION",
            "reason": "原理图或 PCB 网表解析失败",
            "blocks": [{"code": "SYNC.NETLIST_PARSE_FAILED", "detail": f"sch={bool(sch_nl)}, pcb={bool(pcb_nl)}"}],
            "warns": [],
        }

    blocks = []
    warns = []

    # 1. 原理图 ERC 悬空/未连接检查（防反向毁板导入 SC-17；支持旧板 --baseline-erc 增量差分）
    sch_erc = rec.get("schErc")
    float_erc = []
    hist_float_erc = []
    other_erc = []
    base_fps = _erc_float_fingerprints(baseline_erc) if baseline_erc is not None else None
    if isinstance(sch_erc, list):
        for item in sch_erc:
            if not isinstance(item, dict):
                continue
            rule = str(item.get("rule") or "").upper()
            if rule in FLOAT_ERC_RULES:
                if base_fps is not None:
                    item_fps = _erc_float_fingerprints([item])
                    if item_fps and item_fps.issubset(base_fps):
                        hist_float_erc.append(item)
                        continue
                float_erc.append(item)
            else:
                other_erc.append(item)
    else:
        blocks.append({"code": "SYNC.SCH_ERC_INVALID", "detail": str(sch_erc)})

    hard_erc = [x for x in (sch_erc if isinstance(sch_erc, list) else [])
                if isinstance(x, dict) and str(x.get("type", "")).lower() in ("error", "fatal")]
    if hard_erc:
        blocks.append({"code": "SYNC.SCH_ERC_ERROR", "count": len(hard_erc), "items": hard_erc})
        other_erc = [x for x in other_erc if x not in hard_erc]
    if float_erc:
        blocks.append({
            "code": "SYNC.SCH_FLOATING_ERC",
            "count": len(float_erc),
            "detail": "原理图存在新增/未基线化的悬空引脚或悬空导线 ERC，严禁直接执行 importChanges（否则会清空 PCB 既有正常网络）",
            "items": float_erc,
        })
    if hist_float_erc:
        warns.append({
            "code": "SYNC.SCH_FLOATING_ERC_HISTORICAL",
            "count": len(hist_float_erc),
            "detail": "存在与原板基线 ERC 一致的历史悬空/NC 引脚（零新增悬空，已按 --baseline-erc 降级为 WARN）",
            "items": hist_float_erc,
        })
    if other_erc:
        warns.append({
            "code": "SYNC.SCH_ERC_OTHER",
            "count": len(other_erc),
            "detail": "原理图存在非悬空类 ERC 告警，同步前建议清零",
            "items": other_erc,
        })

    # 2. 器件增删对比
    s_des = set(sch_nl["by_des"].keys())
    p_des = set(pcb_nl["by_des"].keys())
    only_sch = sorted(s_des - p_des)
    only_pcb = sorted(p_des - s_des)
    if only_sch:
        blocks.append({"code": "SYNC.COMP_MISSING_IN_PCB", "count": len(only_sch), "designators": only_sch})
    if only_pcb:
        blocks.append({"code": "SYNC.COMP_EXTRA_IN_PCB", "count": len(only_pcb), "designators": only_pcb})

    # 3. 共同器件属性与封装对比
    common = sorted(s_des & p_des)
    uid_diffs, fp_diffs, dev_diffs, val_diffs, mpn_diffs, sup_diffs, bom_diffs = [], [], [], [], [], [], []
    for d in common:
        sp = sch_nl["by_des"][d]["props"]
        pp = pcb_nl["by_des"][d]["props"]
        if sch_nl["by_des"][d]["uid"] != pcb_nl["by_des"][d]["uid"]:
            uid_diffs.append({"designator": d, "sch": sch_nl["by_des"][d]["uid"], "pcb": pcb_nl["by_des"][d]["uid"]})
        sfp = str(sp.get("FootprintName") or sp.get("Footprint") or "")
        pfp = str(pp.get("FootprintName") or pp.get("Footprint") or "")
        if sfp != pfp:
            fp_diffs.append({"designator": d, "sch": sfp, "pcb": pfp})
        if str(sp.get("Device") or "") != str(pp.get("Device") or ""):
            dev_diffs.append({"designator": d, "sch": sp.get("Device"), "pcb": pp.get("Device")})
        if str(sp.get("Value") or "") != str(pp.get("Value") or ""):
            val_diffs.append({"designator": d, "sch": sp.get("Value"), "pcb": pp.get("Value")})
        if str(sp.get("Manufacturer Part") or "") != str(pp.get("Manufacturer Part") or ""):
            mpn_diffs.append({"designator": d, "sch": sp.get("Manufacturer Part"), "pcb": pp.get("Manufacturer Part")})
        if str(sp.get("Supplier Part") or "") != str(pp.get("Supplier Part") or ""):
            sup_diffs.append({"designator": d, "sch": sp.get("Supplier Part"), "pcb": pp.get("Supplier Part")})
        if str(sp.get("Add into BOM") or "") != str(pp.get("Add into BOM") or ""):
            bom_diffs.append({"designator": d, "sch": sp.get("Add into BOM"), "pcb": pp.get("Add into BOM")})

    if fp_diffs:
        blocks.append({"code": "SYNC.FOOTPRINT_MISMATCH", "count": len(fp_diffs), "items": fp_diffs})
    if val_diffs:
        blocks.append({"code": "SYNC.VALUE_MISMATCH", "count": len(val_diffs), "items": val_diffs})
    if mpn_diffs:
        blocks.append({"code": "SYNC.MPN_MISMATCH", "count": len(mpn_diffs), "items": mpn_diffs})
    if sup_diffs:
        blocks.append({"code": "SYNC.SUPPLIER_PART_MISMATCH", "count": len(sup_diffs), "items": sup_diffs})
    if bom_diffs:
        blocks.append({"code": "SYNC.BOM_FLAG_MISMATCH", "count": len(bom_diffs), "items": bom_diffs})
    if dev_diffs:
        warns.append({"code": "SYNC.DEVICE_ID_MISMATCH", "count": len(dev_diffs), "items": dev_diffs})
    if uid_diffs:
        warns.append({"code": "SYNC.UNIQUE_ID_MISMATCH", "count": len(uid_diffs), "items": uid_diffs})

    # 4. 引脚-网络连接拓扑对比
    sch_net_pins = defaultdict(set)
    pcb_net_pins = defaultdict(set)
    for d in sorted(s_des):
        for pn, pi in sch_nl["by_des"][d]["pins"].items():
            if pi["net"]:
                sch_net_pins[pi["net"]].add(f"{d}.{pn}")
    for d in sorted(p_des):
        for pn, pi in pcb_nl["by_des"][d]["pins"].items():
            if pi["net"]:
                pcb_net_pins[pi["net"]].add(f"{d}.{pn}")

    auto_rename = []
    topo_diffs = []
    for d in common:
        sp = sch_nl["by_des"][d]["pins"]
        pp = pcb_nl["by_des"][d]["pins"]
        all_pins = sorted(set(sp.keys()) | set(pp.keys()), key=lambda x: (0, int(x)) if x.isdigit() else (1, x))
        for pn in all_pins:
            sn = sp.get(pn, {}).get("net", "<MISSING>")
            pnet = pp.get(pn, {}).get("net", "<MISSING>")
            if sn != pnet:
                s_grp = sch_net_pins.get(sn, set()) if sn and sn != "<MISSING>" else set()
                p_grp = pcb_net_pins.get(pnet, set()) if pnet and pnet != "<MISSING>" else set()
                if _is_auto_net(sn) and _is_auto_net(pnet) and s_grp == p_grp:
                    auto_rename.append({"pin": f"{d}.{pn}", "sch": sn, "pcb": pnet})
                else:
                    topo_diffs.append({"pin": f"{d}.{pn}", "sch": sn, "pcb": pnet})

    if topo_diffs:
        blocks.append({"code": "SYNC.PIN_NET_MISMATCH", "count": len(topo_diffs), "items": topo_diffs})
    if auto_rename:
        rename_map = sorted({(x["pcb"], x["sch"]) for x in auto_rename})
        blocks.append({
            "code": "SYNC.AUTO_NET_RENUMBERED",
            "count": len(auto_rename),
            "rename_map": [{"pcb_old": old, "sch_new": new} for old, new in rename_map],
            "items": auto_rename,
        })

    # 5. PCB 铜层图元孤网检查
    sch_all_nets = set(sch_net_pins.keys())
    orphan_copper = {}
    usage = rec.get("pcbNetUsage") or {}
    for kind in ("pad", "line", "via", "pour", "fill"):
        bucket = usage.get(kind) or {}
        orphan = {k: v for k, v in bucket.items() if k and k not in sch_all_nets}
        if orphan:
            orphan_copper[kind] = orphan
    if orphan_copper:
        blocks.append({"code": "SYNC.PCB_ORPHAN_COPPER_NET", "items": orphan_copper})

    # 6. 原生 PCB DRC Netlist Error
    drc_cats = rec.get("pcbDrcCats")
    netlist_drc = []
    if isinstance(drc_cats, list):
        netlist_drc = [c for c in drc_cats if isinstance(c, dict) and "netlist" in str(c.get("name") or "").lower() and int(c.get("count") or 0) > 0]
    if netlist_drc:
        blocks.append({"code": "SYNC.PCB_DRC_NETLIST_ERROR", "items": netlist_drc})

    # 7. 决策推荐动作（Safe Action Gate）
    block_codes = {b["code"] for b in blocks}
    has_substantive_sch_change = bool(block_codes & {
        "SYNC.COMP_MISSING_IN_PCB", "SYNC.COMP_EXTRA_IN_PCB",
        "SYNC.FOOTPRINT_MISMATCH", "SYNC.VALUE_MISMATCH",
        "SYNC.MPN_MISMATCH", "SYNC.SUPPLIER_PART_MISMATCH",
        "SYNC.BOM_FLAG_MISMATCH", "SYNC.PIN_NET_MISMATCH",
    })
    if block_codes & {"SYNC.SCH_FLOATING_ERC", "SYNC.SCH_ERC_ERROR", "SYNC.SCH_ERC_INVALID"}:
        action = "DO_NOT_IMPORT_TO_PCB"
    elif has_substantive_sch_change:
        action = "IMPORT_CHANGES_REQUIRED"
    elif "SYNC.AUTO_NET_RENUMBERED" in block_codes or "SYNC.PCB_ORPHAN_COPPER_NET" in block_codes or "SYNC.PCB_DRC_NETLIST_ERROR" in block_codes:
        action = "SYNC_AUTO_NET_NAMES"
    else:
        action = "SYNC_OK"

    status = "PASS" if not blocks else "BLOCK"
    return {
        "board": board,
        "pcb": pcb_name,
        "status": status,
        "recommended_action": action,
        "summary": {
            "sch_components": sch_nl["count"],
            "pcb_components": pcb_nl["count"],
            "blocks": len(blocks),
            "warns": len(warns),
        },
        "blocks": blocks,
        "warns": warns,
    }


def _print_report(rep):
    s = rep.get("summary") or {}
    print(f"=== [{rep['status']}] {rep['board']} (PCB: {rep['pcb']}) | action={rep['recommended_action']} ===")
    if s:
        print(f"  器件: SCH={s.get('sch_components')} / PCB={s.get('pcb_components')} | BLOCK={s.get('blocks')} WARN={s.get('warns')}")
    for b in rep.get("blocks") or []:
        code = b.get("code")
        cnt = b.get("count")
        extra = ""
        if "designators" in b:
            extra = f" {b['designators']}"
        elif "rename_map" in b:
            extra = f" {b['rename_map']}"
        elif "detail" in b:
            extra = f" {b['detail']}"
        elif "items" in b:
            items = b["items"]
            extra = f" {items[:8] if isinstance(items, list) else items}"
        print(f"  [BLOCK] {code}" + (f" (x{cnt})" if cnt is not None else "") + extra)
    for w in rep.get("warns") or []:
        print(f"  [WARN]  {w.get('code')} (x{w.get('count', 1)}) {w.get('detail', '')}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="原理图 ↔ PCB 全维度同步守卫（只读；支持在线直连与离线 JSON）")
    ap.add_argument("--input", help="离线同步快照 JSON（单板 dict 或 {results:[...]}）")
    ap.add_argument("--board", action="append", help="在线模式下指定目标板名 / PCB 名 / 原理图名（可重复传入，默认当前激活板）")
    ap.add_argument("--all-boards", action="store_true", help="在线模式下扫描工程内所有关联了原理图和 PCB 的板卡")
    ap.add_argument("--baseline-erc", help="可选：旧板基线 ERC JSON（轨道 B 增量改版：仅拦截新增悬空 ERC，历史基线 NC 脚降级 WARN）")
    ap.add_argument("--json-out", help="完整结构化报告输出路径")
    ap.add_argument("--overwrite", action="store_true", help="显式允许覆盖已有 --json-out")
    a = ap.parse_args(argv)

    baseline_erc = None
    if a.baseline_erc:
        try:
            braw = json.loads(Path(a.baseline_erc).read_text(encoding="utf-8-sig"))
            baseline_erc = braw.get("erc") if isinstance(braw, dict) and isinstance(braw.get("erc"), list) else braw
        except (OSError, json.JSONDecodeError) as e:
            print(f"BLOCKED: 读取 --baseline-erc 失败：{e}", file=sys.stderr)
            return 2

    if a.input:
        try:
            raw = json.loads(Path(a.input).read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as e:
            print(f"BLOCKED: 读取 --input 失败：{e}", file=sys.stderr)
            return 2
        recs = raw.get("results") if isinstance(raw, dict) and isinstance(raw.get("results"), list) else ([raw] if isinstance(raw, dict) else None)
        if not recs:
            print("BLOCKED: --input 缺少有效板卡数据", file=sys.stderr)
            return 2
    else:
        js = (
            LIVE_COLLECT_JS
            .replace("__BOARD_NAMES__", json.dumps(a.board or [], ensure_ascii=False))
            .replace("__CHECK_ALL__", "true" if a.all_boards else "false")
        )
        try:
            raw = bc.execute(js, timeout=180)
        except bc.BridgeError as e:
            print(f"BLOCKED: {e}", file=sys.stderr)
            return 2
        if not isinstance(raw, dict) or not isinstance(raw.get("results"), list):
            print("BLOCKED: CLI 未返回有效同步快照", file=sys.stderr)
            return 2
        recs = raw["results"]

    reports = [evaluate_board_sync(r, baseline_erc=baseline_erc) for r in recs]
    for rep in reports:
        _print_report(rep)

    if a.json_out:
        out_p = Path(a.json_out)
        if out_p.exists() and not a.overwrite:
            print(f"BLOCKED: 输出文件已存在，拒绝覆盖：{out_p}（请传 --overwrite）", file=sys.stderr)
            return 2
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps({"reports": reports}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if any(r["status"] == "BLOCKED" for r in reports):
        return 2
    if any(r["status"] == "BLOCK" for r in reports):
        return 1
    return 0


if __name__ == "__main__":
    bc._utf8_stdout()
    sys.exit(main())
