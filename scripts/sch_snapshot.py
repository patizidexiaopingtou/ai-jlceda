#!/usr/bin/env python3
"""原理图一键只读快照助手（可选工具，零前置配置，纯内置 CLI）。

一次拉取指定原理图（默认当前激活页所属原理图）的全部图页器件、封装完整性、
未进网表的幽灵器件（bom=no 且 pcb=no）、工程网表逐网连接表与独立三参 ERC，
帮助原理图评审快速掌握全局，减少重复手写临时探测 JS。
"""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cli_client as bc  # noqa: E402

SNAP_JS = r"""
const orig = await eda.dmt_SelectControl.getCurrentDocumentInfo();
const allSch = (await eda.dmt_Schematic.getAllSchematicsInfo()) || [];
const targetSchName = __SCH_NAME__;
let sch = null;
if (targetSchName) {
  sch = allSch.find(s => s.name === targetSchName || s.uuid === targetSchName || s.parentBoardName === targetSchName);
  if (!sch) throw new Error('未找到原理图/板名：' + targetSchName);
} else {
  const curUuid = orig && orig.uuid;
  sch = allSch.find(s => (s.page || []).some(pg => pg.uuid === curUuid));
  if (!sch && allSch.length === 1) sch = allSch[0];
  if (!sch) throw new Error('当前未激活原理图页，请打开目标原理图或传 --schematic');
}
const pages = [];
let netlist = null;
let erc = null;
try {
  for (const pg of (sch.page || [])) {
    const tabId = await eda.dmt_EditorControl.openDocument(pg.uuid);
    if (tabId && eda.dmt_EditorControl.waitForDocumentReady) {
      await eda.dmt_EditorControl.waitForDocumentReady(tabId, 30000);
    }
    const comps = (await eda.sch_PrimitiveComponent.getAll()) || [];
    const parts = [];
    const ghostParts = [];
    for (const c of comps) {
      if (c.componentType !== 'part') continue;
      const item = {
        id: c.primitiveId,
        designator: c.designator || '',
        mpn: c.manufacturerId || '',
        supplierId: c.supplierId || '',
        bom: !!c.addIntoBom,
        pcb: !!c.addIntoPcb,
        x: c.x,
        y: c.y,
        rotation: c.rotation || 0,
      };
      parts.push(item);
      if (!item.bom && !item.pcb) ghostParts.push(item);
    }
    pages.push({ name: pg.name, uuid: pg.uuid, partCount: parts.length, parts, ghostParts });
  }
  try { netlist = await eda.sch_Netlist.getNetlist(); } catch (e) { netlist = { error: String(e) }; }
  try { erc = await eda.sch_Drc.check(false, false, true); } catch (e) { erc = { error: String(e) }; }
} finally {
  if (orig && orig.uuid) {
    try { await eda.dmt_EditorControl.openDocument(orig.uuid); } catch (e) {}
  }
}
return {
  schematic: { name: sch.name, uuid: sch.uuid, board: sch.parentBoardName || '' },
  pages,
  netlist,
  erc,
};
"""


def summarize_snapshot(raw):
    nl_raw = raw.get("netlist")
    nets = defaultdict(list)
    missing_fp = []
    netlist_comp_count = 0
    if isinstance(nl_raw, str):
        nl = json.loads(nl_raw)
        comps = nl.get("components") or {}
        netlist_comp_count = len(comps)
        for gid, c in comps.items():
            pr = c.get("props") or {}
            des = pr.get("Designator") or gid
            fp = pr.get("FootprintName") or pr.get("Footprint") or ""
            if not fp:
                missing_fp.append(des)
            for pnum, pi in sorted(
                (c.get("pinInfoMap") or {}).items(),
                key=lambda kv: (int(kv[0]) if str(kv[0]).isdigit() else 9999, str(kv[0])),
            ):
                nets[pi.get("net") or ""].append(f"{des}.{pnum}({pi.get('name') or ''})")
    ghosts = []
    for pg in raw.get("pages") or []:
        for g in pg.get("ghostParts") or []:
            ghosts.append({"page": pg.get("name"), **g})
    erc = raw.get("erc")
    erc_err = sum(1 for x in erc if isinstance(x, dict) and x.get("type") == "error") if isinstance(erc, list) else None
    erc_warn = sum(1 for x in erc if isinstance(x, dict) and x.get("type") != "error") if isinstance(erc, list) else None
    return {
        "schematic": raw.get("schematic"),
        "page_count": len(raw.get("pages") or []),
        "pages": [{"name": p["name"], "uuid": p["uuid"], "parts": p["partCount"], "ghosts": len(p["ghostParts"])} for p in (raw.get("pages") or [])],
        "netlist_components": netlist_comp_count,
        "missing_footprints": sorted(missing_fp),
        "ghost_parts": ghosts,
        "erc_errors": erc_err,
        "erc_warnings": erc_warn,
        "erc": erc,
        "nets": {k: nets[k] for k in sorted(nets.keys())},
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="原理图一键只读快照助手（导出全页器件、幽灵件、网表与三参 ERC）")
    ap.add_argument("--schematic", default=None, help="目标原理图名 / 板名 / UUID（缺省为当前激活页所属原理图）")
    ap.add_argument("--out", help="完整快照 JSON 输出路径（默认仅打印摘要）")
    ap.add_argument("--overwrite", action="store_true", help="允许覆盖已有输出文件")
    ap.add_argument("--timeout", type=int, default=90, help="CLI 超时秒数（默认 90s）")
    a = ap.parse_args(argv)
    try:
        js = SNAP_JS.replace("__SCH_NAME__", json.dumps(a.schematic))
        raw = bc.execute(js, timeout=a.timeout)
        if not isinstance(raw, dict):
            raise bc.BridgeError("CLI 返回值不是对象")
        summary = summarize_snapshot(raw)
        if a.out:
            p = Path(a.out)
            if p.exists() and not a.overwrite:
                raise ValueError(f"输出文件已存在，拒绝覆盖：{p}（如需覆盖请传 --overwrite）")
            p.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (bc.BridgeError, ValueError, TypeError, KeyError, OSError, json.JSONDecodeError) as e:
        msg = str(e)
        print(msg if msg.startswith("BLOCKED:") else f"BLOCKED: {msg}", file=sys.stderr)
        return 2

    sch = summary.get("schematic") or {}
    print(f"原理图快照｜{sch.get('board') or sch.get('name')} ({sch.get('name')})｜页数 {summary['page_count']}｜"
          f"网表器件 {summary['netlist_components']}｜网络 {len(summary['nets'])}")
    print(f"  封装缺失: {len(summary['missing_footprints'])} {summary['missing_footprints'][:10] if summary['missing_footprints'] else ''}")
    print(f"  幽灵器件(bom=no,pcb=no): {len(summary['ghost_parts'])}"
          + (f" {[g['designator'] + '@' + g['page'] for g in summary['ghost_parts'][:10]]}" if summary['ghost_parts'] else ""))
    print(f"  三参 ERC: error={summary['erc_errors']} / warn={summary['erc_warnings']}")
    if a.out:
        print(f"  已写入: {a.out}")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.exit(main())
