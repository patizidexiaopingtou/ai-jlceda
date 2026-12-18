#!/usr/bin/env python3
"""CLI 客户端：把一段 JS 通过嘉立创EDA专业版内置 CLI 的 invoke 送进编辑器执行。

这是本 skill **唯一的 EDA 通道**——不依赖任何网关/桥接服务、不需要 Node、
不需要在 EDA 里装扩展。JS 经客户端主程序的 `invoke` 子命令在本地会话内执行。

CLI 返回信封（实测 4.1.126 与 4.1.128）：{ ok:true, value:<JS return>, logs, durationMs }；
execute() 返回 value；ok:false 抛 BridgeError（类名沿用历史，语义=通道错误）。
对外接口：execute / chunks / SAVE_SNIPPET / BridgeError / guard / discover，
供 drc_check.py、export_gerber.py、export_bom_cpl.py 使用。

环境要求：
  - 客户端 >= 4.1.70（内置 CLI）。可执行文件自动探测，或用 JLCEDA_CLI 指定绝对路径。
  - 有一个可用的编辑器会话（用户已打开的窗口即可）。可用 JLCEDA_SESSION 指定 sessionId；
    未指定时自动选第一个 alive 会话（优先 origin=user）。
  - 若宿主注入了 ELECTRON_RUN_AS_NODE / NODE_OPTIONS（如 Electron 类 AI 客户端的终端），
    本模块会清除它们再调用 CLI，避免主程序被当成 node 运行。

退出码：0 成功；2 失败/被拦截（BLOCKED）。本模块只负责"送代码、取结果"，不判断设计是否合格。
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# 红线与卡死接口拦截（下单接口 / 自动布线接口 PC-09 / 会卡死 EDA 的导出接口）
FORBIDDEN_CALLS = re.compile(
    r"\b(placePcbOrder|placeSmtComponentsOrder|placeComponentsOrder)\b"
)
AUTO_ROUTING_CALLS = re.compile(
    r"\b(autoRouting|startAutoRouting)\b"
)
HANG_PRONE_CALLS = re.compile(
    r"\b(getPdfFile|getSvgFile|getPngFile|getDxfFile|getExportDocumentFile)\b"
)

DEFAULT_TIMEOUT = 900  # 秒；execute 的 timeout 参数单位=秒
PROBE_TIMEOUT_MS = 30_000  # doctor / session list 等轻量探活超时（毫秒）
MAX_TIMEOUT_MS = 86_400_000  # CLI --timeout 上限（毫秒）
_SESSION_CACHE = {}  # 单进程内按 cli 路径缓存已选 sessionId，避免分批 invoke 重复拉起 session list


class BridgeError(RuntimeError):
    """通道错误（内置 CLI）。类名沿用历史（上层脚本 except 子句依赖它），与网关/Bridge 无关。"""


def _utf8_stdout():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass


def _clean_env():
    """去掉会破坏 Electron 主程序的宿主变量（WorkBuddy 等 Electron 客户端会注入）。"""
    env = os.environ.copy()
    for k in ("ELECTRON_RUN_AS_NODE", "NODE_OPTIONS"):
        env.pop(k, None)
    return env


def find_cli():
    """返回 CLI 可执行文件路径。优先级：JLCEDA_CLI > PATH(lceda-pro/easyeda-pro) > 常见安装位置。"""
    override = os.environ.get("JLCEDA_CLI")
    if override:
        p = Path(override).expanduser()
        if not p.exists():
            raise BridgeError(f"JLCEDA_CLI 指向的文件不存在：{p}")
        return str(p)
    for name in ("lceda-pro", "easyeda-pro"):
        found = shutil.which(name)
        if found:
            return found
    candidates = [
        Path("/Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro"),
        Path("/Applications/EasyEDA Pro.app/Contents/MacOS/EasyEDA-Pro"),
        Path.home() / "bin/lceda-pro",
        Path("/opt/lceda-pro/lceda-pro"),
        Path("/opt/easyeda-pro/easyeda-pro"),
    ]
    if os.name == "nt":
        for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
            if base:
                candidates.extend([
                    Path(base) / "Programs" / "LCEDA-Pro" / "lceda-pro.exe",
                    Path(base) / "LCEDA-Pro" / "lceda-pro.exe",
                    Path(base) / "EasyEDA-Pro" / "easyeda-pro.exe",
                ])
    for p in candidates:
        if p.exists():
            return str(p)
    raise BridgeError(
        "未找到嘉立创EDA专业版 CLI。请安装 4.1.70+ 客户端，或用 JLCEDA_CLI 指定可执行文件绝对路径。"
    )


def _run_cli(cli, args, timeout_ms=DEFAULT_TIMEOUT * 1000):
    """调用 CLI 子命令，返回解析后的 JSON 信封。stdout 可能被日志污染，取第一行合法 JSON。"""
    cmd = [cli] + args
    try:
        proc = subprocess.run(
            cmd, env=_clean_env(), capture_output=True, text=True,
            timeout=max(30, timeout_ms / 1000 + 20), encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        raise BridgeError(f"CLI 调用超时：{' '.join(args[:2])}")
    except OSError as e:
        raise BridgeError(f"无法启动 CLI：{e}")
    out = (proc.stdout or "").strip()
    # 先按整段解析（CLI 可能输出多行美化 JSON），失败再逐行找 JSON 对象（宿主可能在前后夹日志）
    parsed = None
    try:
        whole = json.loads(out)
        if isinstance(whole, dict) and ("ok" in whole or "success" in whole):
            parsed = whole
    except Exception:
        parsed = None
    if parsed is None:
        for line in out.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                cand = json.loads(line)
                if isinstance(cand, dict) and ("ok" in cand or "success" in cand):
                    parsed = cand
                    break
            except Exception:
                continue
    if parsed is None:
        tail = out[-300:] if out else "(空)"
        err = (proc.stderr or "").strip()[-300:]
        raise BridgeError(f"CLI 未返回 JSON 信封。stdout尾部={tail!r} stderr尾部={err!r}")
    return parsed


def list_alive_sessions(cli):
    """列出所有 alive 会话摘要（多窗口防误写参考板用）。"""
    env = _run_cli(cli, ["session", "list"], timeout_ms=PROBE_TIMEOUT_MS)
    if not env.get("ok"):
        raise BridgeError(f"session list 失败：{env.get('error', {})}")
    sessions = env.get("value") or []
    return [
        {
            "sessionId": s.get("sessionId"),
            "origin": s.get("origin"),
            "title": s.get("title"),
            "status": s.get("status"),
        }
        for s in sessions
        if s.get("status") == "alive"
    ]


def _pick_session(cli, refresh=False):
    """自动选一个 alive 会话：优先 origin=user，其次第一个 alive。可用 JLCEDA_SESSION 覆盖。"""
    forced = os.environ.get("JLCEDA_SESSION")
    if forced:
        return forced
    if not refresh and cli in _SESSION_CACHE:
        return _SESSION_CACHE[cli]
    alive = list_alive_sessions(cli)
    if not alive:
        _SESSION_CACHE.pop(cli, None)
        raise BridgeError("没有可用的编辑器会话。请打开嘉立创EDA专业版窗口，或用 CLI open 创建会话。")
    users = [s for s in alive if s.get("origin") == "user"]
    chosen = (users or alive)[0]
    _SESSION_CACHE[cli] = chosen["sessionId"]
    return chosen["sessionId"]


def discover():
    """doctor 探活，返回 health dict（无网关、无端口；本函数只读，不改环境）。"""
    cli = find_cli()
    env = _run_cli(cli, ["doctor"], timeout_ms=PROBE_TIMEOUT_MS)
    if not env.get("ok"):
        raise BridgeError(f"doctor 失败：{env.get('error', {})}")
    val = env.get("value")
    if not isinstance(val, dict):
        raise BridgeError("doctor 返回值不是对象（通道异常）")
    return {
        "service": "lceda-cli",
        "edaConnected": bool(val.get("connected")),
        "versionMatch": bool(val.get("versionMatch")),
        "cli": cli,
        "doctor": val,  # 原始 doctor 输出（版本/端点等），仅供本机排查
    }


def guard(code: str, allow_hang=False):
    """执行前拦截。红线直接抛错；已知会卡死 EDA 的接口默认也拦截。"""
    m = FORBIDDEN_CALLS.search(code)
    if m:
        raise BridgeError(
            f"BLOCKED: 代码含 {m.group(1)}，会真实下单/开订单页，Skill 不允许调用。"
            "请由用户在 EDA 界面自行操作。"
        )
    ar = AUTO_ROUTING_CALLS.search(code)
    if ar:
        raise BridgeError(
            f"BLOCKED: 代码含 {ar.group(1)}，本 skill 永久禁止自动布线（PC-09）。"
            "请按分区、关键回路优先与短直正交+45°短切角规范全手动规划并经 pcb_PrimitiveLine / pcb_PrimitiveVia 写入。"
        )
    h = HANG_PRONE_CALLS.search(code)
    if h and not allow_hang:
        raise BridgeError(
            f"BLOCKED: 代码含 {h.group(1)}，实测会让 EDA 卡死（BR-06），默认拒绝。"
            "本流程用不到它；确需使用请在 EDA 界面手动导出。"
        )


def execute(code: str, window_id=None, timeout=DEFAULT_TIMEOUT, allow_hang=False):
    """执行 JS 并返回其结果（CLI 信封的 value 字段）。timeout 单位=秒。
    window_id 显式传入时视作 sessionId；未传则自动选 alive 会话。
    """
    guard(code, allow_hang=allow_hang)
    cli = find_cli()
    sid = window_id or _pick_session(cli)
    timeout_ms = min(max(int(timeout * 1000), 1), MAX_TIMEOUT_MS)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
            f.write(code)
            tmp = f.name
        env = _run_cli(cli, [
            "invoke", "--session", str(sid), "--code-file", tmp,
            "--timeout", str(timeout_ms),
        ], timeout_ms=timeout_ms)
    finally:
        if tmp:
            try:
                Path(tmp).unlink(missing_ok=True)
            except Exception:
                pass
    if not env.get("ok"):
        err = env.get("error") or {}
        err_msg = f"{err.get('code', '')} {err.get('message', err)}"
        if window_id is None and not os.environ.get("JLCEDA_SESSION") and "session" in err_msg.lower():
            _SESSION_CACHE.pop(cli, None)
        raise BridgeError(f"EDA/CLI 报错：{err_msg}")
    value = env.get("value")
    if value is None:
        # ok:true 只代表 JS 跑完；没有 value 说明脚本没 return 或返回 undefined。
        # 按通道异常 BLOCKED，绝不把 None 当成"空结果"继续往下判（否则 DRC/导出会误判成业务结论）。
        raise BridgeError(
            "CLI 返回 ok:true 但没有 value（JS 未 return 或返回 undefined；"
            "注意 CLI 会自动包裹在 async 函数体内，请直接写顶层 await + return { ... }，不要套无 return 的 IIFE）。"
            "通道异常按 BLOCKED 处理。"
        )
    return value


def chunks(seq, n):
    """BR-03：分批。器件 n<=12，导线 n<=15（超过请拆多次 invoke）。"""
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


SAVE_SNIPPET = (
    "const o={};"
    "try{ if(eda.sch_Document&&eda.sch_Document.save){await eda.sch_Document.save();o.sch='ok';} }catch(e){o.schErr=String(e).slice(0,80);}"
    "try{ if(eda.pcb_Document&&eda.pcb_Document.save){await eda.pcb_Document.save();o.pcb='ok';} }catch(e){o.pcbErr=String(e).slice(0,80);}"
    "return o;"
)


def main(argv=None):
    _utf8_stdout()
    ap = argparse.ArgumentParser(description="嘉立创EDA内置 CLI 客户端（本 skill 唯一 EDA 通道）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("health", help="探活 doctor 并列出会话")
    ex = sub.add_parser("exec", help="执行 JS 文件")
    ex.add_argument("file")
    ex.add_argument("--out", help="结果写入该 JSON 文件（不截断）")
    ex.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="秒（默认 900）")
    sub.add_parser("save", help="保存当前原理图与PCB")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "health":
            h = discover()
            cli = h.pop("cli")
            session = None
            alive_sessions = []
            sess_err = None
            try:
                alive_sessions = list_alive_sessions(cli)
            except BridgeError:
                alive_sessions = []
            try:
                session = _pick_session(cli)
            except BridgeError as e:
                sess_err = str(e)
            print(json.dumps({"transport": "cli", "cli": cli, "session": session,
                              "sessions": alive_sessions, **h},
                             ensure_ascii=False, indent=2))
            if not h.get("versionMatch"):
                print("警告：versionMatch=false，客户端与 CLI 版本不一致；请重启编辑器或升级客户端后再用连 EDA 的脚本。",
                      file=sys.stderr)
            if sess_err:
                print(f"BLOCKED: {sess_err}", file=sys.stderr)
                return 2
            return 0 if h.get("edaConnected") else 2
        if a.cmd == "save":
            res = execute(SAVE_SNIPPET)
            print(json.dumps(res, ensure_ascii=False))
            if not isinstance(res, dict) or res.get("schErr") or res.get("pcbErr") or not any(
                res.get(k) == "ok" for k in ("sch", "pcb")
            ):
                print(f"BLOCKED: 保存未成功或返回错误：{res}", file=sys.stderr)
                return 2
            return 0
        code = Path(a.file).read_text(encoding="utf-8")
        res = execute(code, timeout=a.timeout)
        text = json.dumps(res, ensure_ascii=False, indent=2)
        if a.out:
            Path(a.out).write_text(text, encoding="utf-8")
            print(f"OK: 已写入 {a.out} ({len(text)} 字符)")
        else:
            print(text)  # 不截断
        return 0
    except (BridgeError, OSError) as e:
        msg = str(e)
        print(msg if msg.startswith("BLOCKED:") else f"BLOCKED: {msg}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
