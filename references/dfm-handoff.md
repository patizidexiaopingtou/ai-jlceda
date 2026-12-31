# 派工速查

## 0.65 自动派工（优先）

主模型启动调度器，以下命令选一条。$job 为新的任务目录，$S 是本技能根目录，$geometry 为同版本 board.json。仅 run 占用本机客户端，逐板串行执行。

~~~powershell
python -B "$S/scripts/dispatch.py" parse "$reportZip" --board "$board" --out "$job"
python -B "$S/scripts/dispatch.py" inspect "$reportZip" --board "$board" --out "$job" --board-json "$geometry" --category "pth_ar,tht2smd"
python -B "$S/scripts/dispatch.py" run "$gerberZip" --board "$board" --out "$job" --client
~~~

退出 0 代表证据可用且未返回 BLOCK。inspect 只提供定位信息。退出 1 代表检查阻断，应查证据，不自动重跑。退出 2 表示环境、输入或验收有问题。核对 dispatch.json 的会话、调用次数和副模型报告的用量。客户端任务中断时先让受派执行者核实进程归属，确认没有活动任务后再处理用户目录下遗留的 .ai-jlceda-dfm.lock。不可盲删锁。

## 分步派工（仅供调试或调度器无法启动时）

已有执行记录先验收，勿再次派发。

主模型在 PowerShell 设定 $S 为自身技能根目录，$job 为本轮尚不存在的任务目录，$board 为板号和版次。根据现有输入只选一条命令。make 只生成 job.json 与 prompt.txt，不执行 DFM。工具自动定位用户目录下的 OpenCode 技能。

```powershell
python -B "$S/scripts/dfm_handoff.py" make parse "$reportZip" --board "$board" --out "$job"
python -B "$S/scripts/dfm_handoff.py" make inspect "$reportZip" --board "$board" --board-json "$geometry" --category "pth_ar,tht2smd" --out "$job"
python -B "$S/scripts/dfm_handoff.py" make run "$gerberZip" --board "$board" --out "$job"
```

parse 读已有 dfm.zip，inspect 还需同版 board.json。只有 run 从 Gerber 调用客户端。先核对任务模式、文件对应关系和用户授权。make 退出非零时停止发送，防止误用旧目录。确认模型可用后，从新目录派发一次。

```powershell
Push-Location -LiteralPath $job
try {
  $task = Get-Content -LiteralPath prompt.txt -Raw -Encoding UTF8
  opencode.cmd run -m opendisgn/deepseek-v4.1-flash-eco-1214 --format json $task 1>worker.jsonl 2>worker.err
} finally { Pop-Location }
```

副模型在任务目录只执行短指令给出的 work 命令。客户端任务需显式 --client，离线任务禁止此参数。输入摘要变化或输出目录已存在时停止。原生检查一次只派一板，等待结束再派下一板。失败后保留原目录，按失败阶段给原执行者新派恢复任务。

主模型检查 worker.jsonl 的工具调用、result/receipt.json、result/report.json 和 result/execution.log。客户端任务另核对 result/native/dfm-result/dfm.zip。以原脚本和产物为准，OpenCode 进程退出成功不等于检查通过。大文件留在本机，无需把全量输出粘回主会话。
