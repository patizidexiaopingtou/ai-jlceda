#!/usr/bin/env python3
"""DFM 派工。主模型 make 只生成任务单，副模型 work 调用现有脚本。退出码沿用原脚本，2 表示阻塞。"""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
HOME = Path.home() / ".config/opencode/skills/ai-jlceda/scripts"


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def dump(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def make(a):
    if not a.board or not all(c.isalnum() or c in '-_.+' for c in a.board):
        raise ValueError("板号只用中英文、数字及 -_.+")
    folder = a.out.resolve()
    tool = HOME / "jlc_dfm_check.py"
    worker = HOME / HERE.name
    if digest(worker) != digest(HERE):
        raise ValueError("两端派工工具版本不同")
    if a.mode == "inspect" and not (a.category and a.board_json):
        raise ValueError("inspect 需要 --category 与 --board-json")
    if a.mode != "inspect" and (a.category or a.board_json):
        raise ValueError("只有 inspect 使用定位参数")
    inputs = {"source": a.source.resolve(strict=True), "tool": tool, "worker": worker}
    if a.board_json:
        inputs["board"] = a.board_json.resolve(strict=True)
    if a.source.name.lower() == "dfm.zip" and a.mode == "run":
        raise ValueError("已有报告请选择 parse 或 inspect")
    job = dict(board=a.board, mode=a.mode, category=a.category,
               files={k: dict(path=str(v), sha256=digest(v)) for k,v in inputs.items()})
    flag = " --client" if a.mode == "run" else ""
    scope = "仅允许本任务独占本机DFM客户端，禁止下单、改规则和强杀进程" if flag else "只读离线，禁止打开客户端"
    prompt = (f"[目标]副模型执行 {a.mode}，板号 {a.board}。工作目录已设为任务单目录。"
              f"[边界]{scope}。不搜索、不另行委派、不改输入或工程，不联网。"
              f"[命令]只运行一次 python -B {worker.as_posix()} work{flag} "
              "[回传]等待结束，按实际退出码和回执简报板号、哈希前缀、红项类别与输出路径。"
              "退出1是检查结果，禁止重复跑。阻塞回报失败步骤及日志，不猜测。")
    if any(c in worker.as_posix() for c in " &$'();|"):
        raise ValueError("执行路径含特殊字符，请改用已核实的带引号命令")
    folder.mkdir(parents=True, exist_ok=False)
    dump(folder / "job.json", job)
    (folder / "prompt.txt").write_text(prompt, encoding="utf-8")
    print(folder)


def work(a):
    job = json.loads(Path("job.json").read_text(encoding="utf-8"))
    mode = job["mode"]
    if mode not in ("run","parse","inspect") or a.client != (mode == "run"):
        raise ValueError("客户端许可与任务模式不符")
    files = job["files"]
    tool = HERE.with_name("jlc_dfm_check.py")
    if Path(files["tool"]["path"]).resolve() != tool or Path(files["worker"]["path"]).resolve() != HERE:
        raise ValueError("工具路径不匹配")
    for name, entry in files.items():
        if digest(entry["path"]) != entry["sha256"]:
            raise ValueError("输入已变化 " + name)
    folder = Path("result")
    folder.mkdir(exist_ok=False)
    src = files["source"]["path"]
    args = [sys.executable, "-B", str(tool), mode]
    if mode == "run":
        args += ["--gerber",src,"--out-dir",str(folder/"native"),"--strict-silk"]
    else:
        args += [src]
    if mode == "inspect":
        args += ["--category",job["category"],"--board-json",files["board"]["path"],"--severity","ALL"]
    report = folder / "report.json"
    args += ["--json-out", str(report)]
    with (folder/"execution.log").open("xb") as f:
        rc = subprocess.run(args, stdout=f, stderr=subprocess.STDOUT).returncode
    receipt = dict(board=job["board"], mode=mode, rc=rc, source=files["source"]["sha256"],
                   command=args, log="result/execution.log")
    if report.is_file():
        receipt.update(report=str(report), sha256=digest(report))
        data = json.loads(report.read_text(encoding="utf-8-sig"))
        for k in ("overall","core_red_count","silk_red_count","advisory_red_count","warn_count"):
            if k in data:
                receipt[k] = data[k]
        for k in ("core_red","silk_red","advisory_red"):
            if k+"_items" in data:
                receipt[k] = [v["category"] for v in data[k+"_items"]]
    native = folder/"native/dfm-result/dfm.zip"
    if native.is_file():
        receipt["native"] = digest(native)
    if (not report.is_file() or (mode=="run" and not native.is_file()) or
            any(digest(v["path"]) != v["sha256"] for v in files.values())):
        receipt["blocked"] = "缺少输出或输入发生变化"
        rc = 2
    dump(folder/"receipt.json",receipt)
    print(json.dumps({k:v for k,v in receipt.items() if k!="command"},ensure_ascii=False))
    return rc


def main():
    p = argparse.ArgumentParser(description=__doc__)
    actions = p.add_subparsers(required=True)
    m = actions.add_parser("make")
    m.add_argument("mode",choices=["parse","inspect","run"])
    m.add_argument("source",type=Path)
    m.add_argument("--board",required=True)
    m.add_argument("--out",type=Path,required=True)
    m.add_argument("--category")
    m.add_argument("--board-json",type=Path)
    m.set_defaults(fn=make)
    w = actions.add_parser("work")
    w.add_argument("--client",action="store_true")
    w.set_defaults(fn=work)
    a = p.parse_args()
    return a.fn(a)


if __name__=="__main__":
    try:
        sys.exit(main())
    except (OSError,ValueError,KeyError) as e:
        print("BLOCKED",e,file=sys.stderr)
        sys.exit(2)

