#!/usr/bin/env python3
"""调度已授权的 DFM 副模型任务。只做派工与验收。0 有效，1 检查阻断，2 证据无效或运行失败。"""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

MODEL = "opendisgn/deepseek-v4.1-flash-eco-1214"


def cli():
    # 直接传 argv，避免通过 Windows 批处理解释用户输入。
    exe = shutil.which("opencode.exe" if os.name == "nt" else "opencode")
    if not exe and os.name == "nt":
        shim = shutil.which("opencode.cmd")
        if shim:
            candidate = Path(shim).parent / "node_modules/@opencode/cli/bin/opencode.exe"
            if candidate.is_file():
                exe = str(candidate)
    if not exe:
        raise ValueError("找不到可直接执行的 OpenCode")
    output = subprocess.run([exe, "models"], capture_output=True, timeout=60, check=True)
    if MODEL not in output.stdout.decode("utf8", "replace").split():
        raise ValueError("未找到指定模型，保持原分工")
    return exe


@contextlib.contextmanager
def exclusive(mode):
    if mode != "run":
        yield
        return
    lock = Path.home()/".ai-jlceda-dfm.lock"
    with lock.open("x", encoding="utf8") as stream:
        stream.write(str(os.getpid()))
    # 中断或异常时不释放，避免另一个派工与仍在执行的客户端冲突。
    yield
    lock.unlink()


def read_events(path):
    calls = []
    tokens = {}
    sessions = set()
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        if event["type"] == "error":
            raise ValueError("OpenCode 错误，检查 worker.jsonl")
        if event.get("sessionID"):
            sessions.add(event["sessionID"])
        part = event.get("part", {})
        if event["type"] == "tool_use":
            state = part["state"]
            calls.append(state.get("input", {}).get("command", "").strip())
        if event["type"] == "step_finish":
            for key, value in part.get("tokens", {}).items():
                if isinstance(value, int):
                    tokens[key] = tokens.get(key, 0) + value
    if len(sessions) != 1 or len(calls) != 1:
        raise ValueError("执行事件不符合单次派工要求")
    return calls[0], next(iter(sessions)), tokens


def dispatch(a):
    from dfm_handoff import HOME, make
    from result_guard import verify
    from task_router import route
    if a.assigned:
        raise ValueError("副模型不得递归派工，请直接执行任务单中的 work")
    if route("dfm." + a.mode)["owner"] != "worker":
        raise ValueError("分工规则冲突")
    if (a.mode == "run") != a.client:
        raise ValueError("只有 run 需要显式 --client，离线任务禁止此参数")
    folder = a.out.resolve()
    if folder.exists():
        raise ValueError("目录已存在，直接验收已有任务或改用新目录")
    exe = cli()
    start = time.monotonic()
    with contextlib.redirect_stdout(None):
        make(a)
    prompt = (folder / "prompt.txt").read_text(encoding="utf8")
    job_hash = hashlib.sha256((folder/"job.json").read_bytes()).digest()
    with exclusive(a.mode):
        with (folder/"worker.jsonl").open("xb") as out, (folder/"worker.err").open("xb") as err:
            rc = subprocess.run([exe,"run","-m",MODEL,"--format","json",prompt],
                                cwd=folder,stdout=out,stderr=err,stdin=subprocess.DEVNULL).returncode
    if rc or job_hash != hashlib.sha256((folder/"job.json").read_bytes()).digest():
        raise ValueError("模型执行失败或任务单已改变")
    cmd, session, tokens = read_events(folder/"worker.jsonl")
    expected = "python -B " + (HOME/"dfm_handoff.py").as_posix() + " work"
    if cmd != expected + (" --client" if a.client else ""):
        raise ValueError("实际执行命令与任务单不符")
    result = verify(folder)
    data = dict(board=a.board, requested_model=MODEL, session=session, seconds=round(time.monotonic()-start,2),
                tool_calls=1, reported_tokens=tokens or None, verdict=result)
    with (folder/"dispatch.json").open("x",encoding="utf8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(json.dumps(data, ensure_ascii=False))
    if not result["valid"]:
        return 2
    return 1 if result["status"] == "BLOCK" else 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("parse","inspect","run"))
    p.add_argument("source",type=Path)
    p.add_argument("--board",required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--board-json",type=Path)
    p.add_argument("--category")
    p.add_argument("--client",action="store_true")
    p.add_argument("--assigned",action="store_true")
    try:
        return dispatch(p.parse_args())
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
        print(json.dumps(dict(status="INVALID",error=str(exc)),ensure_ascii=False),file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
