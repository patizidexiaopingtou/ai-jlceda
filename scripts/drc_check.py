#!/usr/bin/env python3
"""原生 DRC 包装：经内置 CLI 调 pcb_Drc.check(strict=true, ui=false, verbose=true)，整理成可读报告。

这是"EDA 原生核对"。它的范围 = 当前规则管理器里已启用的规则；规则被放宽则 DRC 也会跟着放宽，
所以通过 DRC ≠ 满足嘉立创工艺（工艺复核见 gerber_guard / spec_check）。

返回结构（P0 探针实测，见 data/known-pitfalls.json DR-01/DR-02）：
  [{name:'Connection Error', count, list:[{name:<网络>, list:[{errorType, errorObjType, ruleName, net,
    obj1:{typeName,suffix}, explanation:{errData:{position:{x,y}, layerIds,...}}}]}]}]

退出码：0 无错误；1 有 DRC 错误；2 BLOCKED(通信失败/当前不是PCB)。
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cli_client as bc  # noqa: E402  # 纯内置 CLI 通道

DOC_TYPE_PCB = 3

JS = r"""
const d = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (!d || d.documentType !== __PCB__) { return { docType: d ? d.documentType : null }; }
const r = await eda.pcb_Drc.check(true, false, true);
if (!Array.isArray(r)) {
  // 返回 null/undefined/非数组时不得当成"零错误"——那是取数失败，不是 DRC 通过
  return { docType: d.documentType, drcErr: 'pcb_Drc.check 未返回数组（' + (r === null ? 'null' : typeof r) + '）' };
}
const errs = [];
const walk = (n, cat) => {
  if (!n) return;
  if (n.errorType) {
    const e = n.explanation && n.explanation.errData ? n.explanation.errData : {};
    errs.push({
      category: cat, errorType: n.errorType, objType: n.errorObjType || null, rule: n.ruleName || null,
      net: n.net || null, obj: n.obj1 && n.obj1.suffix ? n.obj1.suffix : null,
      obj2: n.obj2 && n.obj2.suffix ? n.obj2.suffix : null,
      x: e.position ? e.position.x : null, y: e.position ? e.position.y : null,
      layers: e.layerIds || null
    });
  }
  if (Array.isArray(n.list)) n.list.forEach(c => walk(c, cat));
};
const cats = [];
for (const c of (r || [])) { cats.push({ name: c.name, count: c.count }); walk(c, c.name); }
let rule = null; try { rule = await eda.pcb_Drc.getCurrentRuleConfigurationName(); } catch (e) {}
return { docType: d.documentType, cats, errs, rule };
"""


def _drc_err_sig(e):
    return (
        str(e.get("category") or ""),
        str(e.get("errorType") or ""),
        str(e.get("net") or ""),
        str(e.get("obj") or ""),
        str(e.get("obj2") or ""),
        round(float(e["x"]), 1) if isinstance(e.get("x"), (int, float)) else None,
        round(float(e["y"]), 1) if isinstance(e.get("y"), (int, float)) else None,
    )


def diff_drc_reports(base_rep, cur_rep):
    """对比基线与当前原生 DRC 报告，返回新增/已消除/历史未变统计。"""
    if not isinstance(base_rep, dict) or not isinstance(base_rep.get("errs"), list):
        raise ValueError("baseline DRC 报告缺少 errs 数组")
    base_sigs = {_drc_err_sig(e) for e in base_rep["errs"] if isinstance(e, dict)}
    cur_errs = [e for e in (cur_rep.get("errs") or []) if isinstance(e, dict)]
    cur_sigs = {_drc_err_sig(e) for e in cur_errs}
    new_errs = [e for e in cur_errs if _drc_err_sig(e) not in base_sigs]
    return {
        "new_errs": new_errs,
        "unchanged_count": len(cur_errs) - len(new_errs),
        "resolved_count": len(base_sigs - cur_sigs),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="原生 DRC（经嘉立创EDA内置 CLI，只读；支持 --baseline 增量差分）")
    ap.add_argument("--limit", type=int, default=20, help="每个类别最多展示多少条（默认20）")
    ap.add_argument("--baseline", help="上次 drc_check 生成的 --json-out 报告（增量模式：仅展示相对基线新增的 DRC 错误）")
    ap.add_argument("--json-out", help="完整错误列表写入 JSON")
    ap.add_argument("--overwrite", action="store_true", help="显式允许覆盖已有 --json-out 文件（与其他守卫脚本参数对齐）")
    a = ap.parse_args(argv)
    try:
        r = bc.execute(JS.replace("__PCB__", str(DOC_TYPE_PCB)))
    except bc.BridgeError as e:
        print(f"BLOCKED: {e}", file=sys.stderr)
        return 2
    if not isinstance(r, dict):
        print(f"BLOCKED: DRC 返回值不是对象（{type(r).__name__}），无法判读；不得当作无错误。", file=sys.stderr)
        return 2
    if r.get("docType") != DOC_TYPE_PCB:
        print(f"BLOCKED: 当前文档类型={r.get('docType')}，不是 PCB，无法执行 PCB DRC。", file=sys.stderr)
        return 2
    if r.get("drcErr"):
        print(f"BLOCKED: 取 DRC 结果失败：{r['drcErr']}（不得当作无错误）。", file=sys.stderr)
        return 2
    errs, cats = r["errs"], r["cats"]
    cat_total = sum(int(c.get("count") or 0) for c in (cats or []) if isinstance(c, dict))
    if cat_total > 0 and not errs:
        print(f"BLOCKED: DRC 分类汇总 count={cat_total} > 0 但未能解析出具体错误明细（API 结构可能变化），不得视为通过。",
              file=sys.stderr)
        return 2
    delta = None
    if a.baseline:
        try:
            base_rep = json.loads(Path(a.baseline).read_text(encoding="utf-8"))
            delta = diff_drc_reports(base_rep, r)
            r["delta"] = delta
        except (OSError, ValueError, json.JSONDecodeError) as e:
            print(f"BLOCKED: 读取 --baseline 失败：{e}", file=sys.stderr)
            return 2
    if a.json_out:
        out_p = Path(a.json_out)
        if out_p.exists() and not a.overwrite:
            print(f"BLOCKED: 输出文件已存在，拒绝覆盖：{out_p}（如需覆盖请显式传 --overwrite）", file=sys.stderr)
            return 2
        try:
            out_p.write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as e:
            print(f"BLOCKED: 写 --json-out 失败（权限/空间/只读）：{e}", file=sys.stderr)
            return 2
    if delta is not None:
        new_errs = delta["new_errs"]
        print(
            f"原生 DRC 增量复核（规则配置：{r.get('rule')}）｜总错误 {len(errs)} 条｜"
            f"新增 {len(new_errs)} 条｜已消除 {delta['resolved_count']} 条｜跳过历史未变 {delta['unchanged_count']} 条"
        )
        for e in new_errs[:a.limit]:
            pos = f"({e['x']:.1f},{e['y']:.1f})" if isinstance(e.get("x"), (int, float)) else ""
            who = " ↔ ".join(x for x in (e["obj"], e["obj2"]) if x) or (e["objType"] or "")
            print(f"   - [新增] {e['category']}｜网络 {e['net']}｜{who} {pos}")
        if not errs:
            print("\n  PASS  当前规则下无 DRC 错误（不代表满足嘉立创工艺，请继续 gerber_guard）")
            return 0
        if not new_errs:
            print(f"\n  PASS(DELTA)  本次改动零新增 DRC 错误（HISTORICAL_DRC={len(errs)}，最终 G4/G5 放行前须跑全量 drc_check.py 清零）")
            return 0
        return 1
    print(f"原生 DRC（规则配置：{r.get('rule')}）｜错误 {len(errs)} 条")
    for c in cats:
        sub = [e for e in errs if e["category"] == c["name"]]
        print(f"\n【{c['name']}】{c['count']} 条")
        shown = 0
        for e in sub:
            if shown >= a.limit:
                print(f"   … 其余 {len(sub) - shown} 条见 --json-out")
                break
            pos = f"({e['x']:.1f},{e['y']:.1f})" if isinstance(e.get("x"), (int, float)) else ""
            who = " ↔ ".join(x for x in (e["obj"], e["obj2"]) if x) or (e["objType"] or "")
            print(f"   - 网络 {e['net']}｜{e['errorType']}｜{who} {pos}")
            shown += 1
    if not errs:
        print("\n  PASS  当前规则下无 DRC 错误（不代表满足嘉立创工艺，请继续 gerber_guard）")
        return 0
    if any(isinstance(c, dict) and "Netlist" in str(c.get("name") or "") for c in (cats or [])):
        print("\n提示：检出 Netlist Error（原理图与 PCB 网表不一致，常见于原理图删建无名导线导致 $1N... 自动网名变更，见 SC-06），"
              "请用 sch_Netlist.getNetlist() 核对 PCB 焊盘网络并同步。")
    print("\n结论：存在 DRC 错误，禁止进入导出放行")
    return 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.exit(main())
