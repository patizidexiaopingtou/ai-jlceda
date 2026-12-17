#!/usr/bin/env python3
"""流程调度（dialogue 模式）：状态、任务清单、用户确认记录。纯本地，不连 EDA。

它不是自动设计器，也不代替任何检查：
  - plan：只打印某任务对应的命令，不执行
  - run ：按白名单调用本 skill 的脚本（无 shell），原样传播退出码；连 EDA 的任务由脚本自己负责
  - confirm：记录"用户已确认某个门禁"。**必须带用户的原话**；Agent 不得自行填写
  - status：显示各门禁的确认状态，以及确认之后被绑定文件是否又变了（STALE）

门禁按顺序：G1 原理图 → G2 库/封装 → G3 布局 → G4 PCB → G5 导出放行。
确认不等于技术通过（见 references/stage-approvals.md）。确认只对当时绑定的文件版本有效，文件变了即失效。
**每个门禁以最近一条记录为准**：通过(1)之后再写入 2(修改后重审)/3(暂停) 会撤销此前的通过，
该门禁回到 PENDING，其后全部门禁连带失效——不得凭更早的通过记录封存。

退出码：0 成功；1 被调用脚本报告问题；2 BLOCKED（参数/顺序/状态不合法）。
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
WF_NAME = "workflow.json"

# 占位符/模板原话：不能当作“用户原话”通过门禁（红线：确认必须用户亲口说）
_PLACEHOLDER_REPLY = re.compile(
    r"^(?:<.*>|\[.*\]|【.*】|（.*）|\(.*\)|\.{2,}|…+|todo|tbd|fixme|placeholder|xxx"
    r"|用户原话|用户确认|待填|待确认|待补充|占位符?|n/?a)$", re.I)

GATES = [
    ("G1", "原理图"),
    ("G2", "库/封装"),
    ("G3", "布局"),
    ("G4", "PCB"),
    ("G5", "导出放行"),
]

CHOICE_WORD = {"1": "通过", "2": "修改后重审", "3": "暂停"}


class WorkflowError(ValueError):
    """workflow.json 存在但不可用（不是合法 JSON / 缺必需字段 / 记录不完整）。"""

# 任务 → (脚本, 固定前置参数, 需要 EDA, 所属门禁阶段, 说明)。仅白名单，不接受任意命令。
TASKS = {
    "spec.validate": ("spec_check.py", ["--validate-data"], False, "—", "规范库自检(来源/原文片段齐全)"),
    "hw.calc": ("hw_calc.py", [], False, "A1/G1", "确定性硬件工程计算(线宽/往返压降/扇出净距/I2C上拉/热耗/分压/电感/RC/TVS/ESD/晶振/过孔)"),
    "chip.check": ("chip_guard.py", ["check"], False, "G1/G2", "芯片特性卡核验(手册溯源/EPAD/与process工艺冲突/I2C撞址)"),
    "chip.sub": ("chip_guard.py", ["compare-sub"], False, "G2", "Pin-to-Pin 替代料隐性差异比对(封装/EPAD/EN/Vref/耐压/ESR)"),
    "chip.placement": ("chip_guard.py", ["export-placement"], False, "G1", "从芯片特性卡编译 placement-rules.json 交接至 P2"),
    "sch.aesthetics": ("schematic_aesthetics_guard.py", [], True, "G1", "原理图美观性与可读性轻量守卫(零spec；默认连EDA，传--input可离线)"),
    "rules.check": ("rules_check.py", [], False, "P1/G3", "设计规则配置 vs 嘉立创工艺(布局布线前先定尺子，需 --config 或 --preset)"),
    "pcb.snapshot": ("pcb_routing_guard.py", ["snapshot"], True, "G3", "清线/布局前冻结受保护机械孔白名单"),
    "pcb.board_snap": ("pcb_routing_guard.py", ["snapshot-board"], True, "G3/G4", "一次 CLI 拉取全板统一快照，供全部守卫与泪滴离线复用"),
    "pcb.svg": ("pcb_routing_guard.py", ["render-svg"], False, "G3/G4", "纯标准库从板级快照离线渲染分层 SVG 预览图"),
    "pcb.placement": ("pcb_routing_guard.py", ["check-placement"], True, "G3", "布局块级 near/apart 距离约束校验(默认连EDA；传--input可离线)"),
    "pcb.holes": ("pcb_routing_guard.py", ["verify-holes"], True, "G4", "清线/布线后断言受保护机械孔 100% 一致(默认连EDA；传--current可离线)"),
    "pcb.routing": ("pcb_routing_guard.py", ["check-routing"], True, "G4", "稳定性与效率全维布线守卫(硬拦锐角/直角/任意斜线/悬空残线；告警长45°/缺回流地孔/双层割地/过多过孔)"),
    "pcb.power": ("pcb_routing_guard.py", ["check-power-widths"], True, "G4", "后布线电源/大电流网络最小线宽与过孔审计(默认连EDA；传--input可离线)"),
    "pcb.drc": ("drc_check.py", [], True, "G4", "EDA 原生严格 DRC(只读)"),
    "export.gerber": ("export_gerber.py", [], True, "G5", "导出 Gerber 并完整取回(拒绝覆盖)"),
    "export.bomcpl": ("export_bom_cpl.py", [], True, "G5", "导出 BOM+坐标并规范化"),
    "gerber.guard": ("gerber_guard.py", [], False, "G5", "Gerber 包独立复核"),
    "bomcpl.check": ("bom_cpl_guard.py", ["check"], False, "G5", "BOM/坐标 格式复核"),
    "bomcpl.normalize": ("bom_cpl_guard.py", ["normalize"], False, "G5", "EDA 原生 BOM/坐标 → UTF-8 逗号 CSV"),
    "release": ("release.py", [], False, "G5", "当场复核并按 G1–G5 哈希留痕本地封存发布包(不上传不下单)"),
    "tests": ("../tests/run_tests.py", [], False, "—", "本 skill 的缺陷注入测试"),
}


def _utf8():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass


def sha256_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def wf_path(project):
    return Path(project) / WF_NAME


def load_wf(project):
    p = wf_path(project)
    if not p.exists():
        raise FileNotFoundError(f"{p} 不存在，请先 init --apply")
    try:
        wf = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise WorkflowError(f"{p} 不是合法 JSON：{e}") from e
    if not isinstance(wf, dict) or not isinstance(wf.get("confirmations"), list) \
            or not isinstance(wf.get("files"), dict) or "project" not in wf \
            or not isinstance(wf["files"].get("process"), str):
        raise WorkflowError(f"{p} 缺必需字段（project / files.process / confirmations），请人工修复或另建工程目录")
    for c in wf["confirmations"]:
        if not isinstance(c, dict) or c.get("gate") not in [g for g, _n in GATES] \
                or "choice" not in c or "user_reply" not in c or "at" not in c \
                or not isinstance(c.get("bound", {}), dict):
            raise WorkflowError(f"{p} 的确认记录不完整：{c!r}")
    return wf


def save_wf(project, wf):
    wf_path(project).write_text(json.dumps(wf, ensure_ascii=False, indent=2), encoding="utf-8")


# ───────────────────────── init ─────────────────────────
def template():
    return {
        "schema_version": 1,
        "mode": "dialogue",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "project": None,
        "files": {"process": "process.json", "gerber": None, "bom": None, "cpl": None},
        "confirmations": [],
        "note": "dialogue 模式：confirm 只记录用户原话与绑定文件哈希，不是技术通过，也不是电子签名。",
    }


def cmd_init(a):
    d = Path(a.project)
    if not d.is_dir():
        print(f"BLOCKED: 目录不存在 {d}", file=sys.stderr)
        return 2
    wf, pf = wf_path(d), d / "process.json"
    if wf.exists():
        print(f"BLOCKED: {wf} 已存在，拒绝覆盖", file=sys.stderr)
        return 2
    print(f"将创建：{wf}\n将创建：{pf}（工艺声明模板，layers/copper_oz 等为 null，必须由用户填写）")
    if not a.apply:
        print("（预览；加 --apply 才写入）")
        return 0
    tpl = json.loads((ROOT / "assets" / "process.template.json").read_text(encoding="utf-8"))
    if pf.exists():
        print(f"注：{pf} 已存在，保留不动")
    else:
        pf.write_text(json.dumps(tpl, ensure_ascii=False, indent=2), encoding="utf-8")
    w = template()
    w["project"] = a.name or d.name
    save_wf(d, w)
    print("OK：已创建。请先填写 process.json 的工艺声明。")
    return 0


# ───────────────────────── status ─────────────────────────
def bound_state(c, project):
    """确认时绑定的文件，现在哈希是否还一致。返回 ('OK'|'STALE'|'MISSING', [变化的文件])。"""
    changed, missing = [], []
    for rel, h in c.get("bound", {}).items():
        p = Path(project) / rel
        if not p.exists():
            missing.append(rel)
        elif sha256_file(p) != h:
            changed.append(rel)
    if missing:
        return "MISSING", missing
    return ("STALE", changed) if changed else ("OK", [])


def gate_status(wf, project):
    """每个门禁取**最近一条**记录；只有最近一条是"通过(1)"且绑定未变才算 CONFIRMED。

    通过之后再写入 2(修改后重审)/3(暂停) 会撤销此前的通过：该门禁回到 PENDING，
    其后全部门禁连带失效（不得凭更早的通过记录放行）。
    """
    out, prev_ok = [], True
    for gid, name in GATES:
        cs = [c for c in wf["confirmations"] if c["gate"] == gid]
        if not cs:
            out.append((gid, name, "PENDING", "尚未确认", None))
            prev_ok = False
            continue
        c = cs[-1]
        if c["choice"] != "1":
            word = CHOICE_WORD.get(c["choice"], c["choice"])
            out.append((gid, name, "PENDING",
                        f"最近一次记录为「{word}」（{c['at']}｜用户原话：{c['user_reply']!r}），门禁未通过，需重新确认", c))
            prev_ok = False
            continue
        st, why = bound_state(c, project)
        if st != "OK":
            out.append((gid, name, "STALE", f"绑定文件已变化/缺失：{why}，需重新确认", c))
            prev_ok = False
        elif not prev_ok:
            out.append((gid, name, "STALE", "前序门禁已失效，本门禁需重新确认", c))
        else:
            out.append((gid, name, "CONFIRMED", f"{c['at']}｜用户原话：{c['user_reply']!r}", c))
    return out


def cmd_status(a):
    try:
        wf = load_wf(a.project)
    except (FileNotFoundError, WorkflowError) as e:
        print(f"BLOCKED: {e}", file=sys.stderr)
        return 2
    print(f"工程：{wf['project']}｜模式：{wf.get('mode', 'dialogue')}")
    pf = Path(a.project) / wf["files"]["process"]
    if pf.exists():
        try:
            pr = json.loads(pf.read_text(encoding="utf-8"))
            miss = [k for k in ("layers", "copper_oz") if pr.get(k) is None]
            print("工艺声明：" + ("完整(必填项已填)" if not miss else f"未完成，缺 {miss}（不猜工艺，相关任务将 BLOCKED）"))
        except json.JSONDecodeError:
            print("工艺声明：process.json 不是合法 JSON")
    else:
        print("工艺声明：process.json 不存在")
    for gid, name, st, msg, _c in gate_status(wf, a.project):
        print(f"  {gid} {name:<6} {st:<10} {msg}")
    print("提示：CONFIRMED 只表示用户在对话中确认过那个版本，不代表技术通过。")
    return 0


# ───────────────────────── confirm ─────────────────────────
def cmd_confirm(a):
    try:
        wf = load_wf(a.project)
    except (FileNotFoundError, WorkflowError) as e:
        print(f"BLOCKED: {e}", file=sys.stderr)
        return 2
    ids = [g for g, _ in GATES]
    if a.gate not in ids:
        print(f"BLOCKED: 未知门禁 {a.gate}，可选 {ids}", file=sys.stderr)
        return 2
    if not a.user_reply.strip():
        print("BLOCKED: 必须提供 --user-reply（用户在对话里的原话）。Agent 不得自行代答。", file=sys.stderr)
        return 2
    if _PLACEHOLDER_REPLY.match(a.user_reply.strip()):
        print(f"BLOCKED: --user-reply={a.user_reply!r} 是占位符/模板，不是用户原话。"
              "请粘贴用户在对话中的实际回复（Agent 不得自行代答）。", file=sys.stderr)
        return 2
    if a.choice not in ("1", "2", "3"):
        print("BLOCKED: --choice 只能是 1(通过) / 2(修改后重审) / 3(暂停)", file=sys.stderr)
        return 2
    sts = {g: s for g, _n, s, _m, _c in gate_status(wf, a.project)}
    if a.choice == "1":
        i = ids.index(a.gate)
        if i > 0 and sts[ids[i - 1]] != "CONFIRMED":
            print(f"BLOCKED: 前序门禁 {ids[i - 1]} 当前为 {sts[ids[i - 1]]}，不能确认 {a.gate}（按顺序推进）", file=sys.stderr)
            return 2
        if not a.bind:
            print("BLOCKED: 通过(1)必须用 --bind 指定被确认的文件（如 process.json、Gerber zip），以便变化后自动失效", file=sys.stderr)
            return 2
    bound = {}
    proj_root = Path(a.project).resolve()
    for rel in a.bind or []:
        rp = Path(rel)
        if rp.is_absolute() or ".." in rp.parts:
            print(f"BLOCKED: --bind 只能是工程目录内的相对路径（不得越出工程目录）：{rel}", file=sys.stderr)
            return 2
        p = Path(a.project) / rel
        if not p.is_file():
            print(f"BLOCKED: 绑定文件不存在 {p}", file=sys.stderr)
            return 2
        try:
            p.resolve().relative_to(proj_root)
        except ValueError:
            print(f"BLOCKED: 绑定文件解析后不在工程目录内（可能是符号链接）：{rel}", file=sys.stderr)
            return 2
        bound[Path(rel).as_posix()] = sha256_file(p)
    rec = {"gate": a.gate, "choice": a.choice, "user_reply": a.user_reply, "note": a.note or "",
           "bound": bound, "at": datetime.now().isoformat(timespec="seconds")}
    wf["confirmations"].append(rec)
    save_wf(a.project, wf)
    word = CHOICE_WORD[a.choice]
    if a.choice != "1":
        print(f"OK：{a.gate} 记录为「{word}」。注意：该门禁此前的通过记录已被撤销，需重新确认后才能封存。")
    else:
        print(f"OK：{a.gate} 记录为「{word}」；绑定 {len(bound)} 个文件。")
    return 0


# ───────────────────────── plan / run ─────────────────────────
def build_cmd(task, extra):
    script, pre, needs_eda, _stage, _desc = TASKS[task]
    return [sys.executable, str(SCRIPTS / script), *pre, *extra], needs_eda


def cmd_plan(a):
    if a.task == "list":
        for t, (s, _p, eda, stage, d) in TASKS.items():
            print(f"  {t:<17} {'[连EDA]' if eda else '[离线]':<8} {stage:<3} {d}")
        return 0
    if a.task not in TASKS:
        print(f"BLOCKED: 未知任务 {a.task}（plan list 查看全部）", file=sys.stderr)
        return 2
    cmd, eda = build_cmd(a.task, a.extra)
    print(("[连 EDA] " if eda else "[离线] ") + " ".join(f'"{c}"' if " " in c else c for c in cmd))
    return 0


def cmd_run(a):
    if a.task not in TASKS:
        print(f"BLOCKED: 未知任务 {a.task}（只接受白名单任务）", file=sys.stderr)
        return 2
    cmd, eda = build_cmd(a.task, a.extra)
    if eda:
        print("注意：此任务会连接运行中的 EDA（只读操作）。", file=sys.stderr)
    # 不改 cwd：脚本自身按 __file__ 定位 skill 资源，相对路径参数按调用者当前目录解析
    r = subprocess.run(cmd)  # 无 shell
    return r.returncode


def main(argv=None):
    _utf8()
    ap = argparse.ArgumentParser(description="嘉立创EDA 流程调度（dialogue）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init"); i.add_argument("project"); i.add_argument("--name"); i.add_argument("--apply", action="store_true")
    s = sub.add_parser("status"); s.add_argument("project")
    c = sub.add_parser("confirm")
    c.add_argument("project"); c.add_argument("--gate", required=True)
    c.add_argument("--choice", required=True, help="1通过 2修改后重审 3暂停")
    c.add_argument("--user-reply", required=True, help="用户在对话中的原话")
    c.add_argument("--bind", action="append", help="被确认的文件(相对工程目录)，可多次")
    c.add_argument("--note")
    for nm in ("plan", "run"):
        p = sub.add_parser(nm); p.add_argument("--task", required=True)
        p.add_argument("extra", nargs=argparse.REMAINDER, help="-- 之后的参数原样传给脚本")
    a = ap.parse_args(argv)
    if getattr(a, "extra", None) and a.extra and a.extra[0] == "--":
        a.extra = a.extra[1:]
    try:
        return {"init": cmd_init, "status": cmd_status, "confirm": cmd_confirm, "plan": cmd_plan, "run": cmd_run}[a.cmd](a)
    except OSError as e:
        # 磁盘满 / 权限不足 / 只读盘：写 workflow.json 失败必须报 BLOCKED，而不是 traceback
        print(f"BLOCKED: 写盘失败（权限/空间/只读）：{e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
