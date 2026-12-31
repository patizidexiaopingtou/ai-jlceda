# 全量脚本 CLI 命令速查与模板索引

## 目录

0 环境和模板 · 1 离线计算 · 2 原理图 · 3 PCB 布局布线 · 4 制造与封存

> 离线脚本仅依赖 Python 3.8+ 标准库；在线脚本仅走嘉立创 EDA / EasyEDA Pro 内置 CLI。完整脚本列表见 `$S/scripts/`（共 27 个）；任一脚本均可跑 `python -B $S/scripts/<name>.py --help` 核对精确参数，**严禁猜测脚本名或参数名**。

## 0. 环境初始化、工作区与模板索引

- **路径初始化**：先将 `$S` 设为当前加载的 `SKILL.md` 所在绝对路径（PowerShell: `$S = "<skill-root>"`，命令间用 `;` 勿用 `&&`；Bash: `S="<skill-root>"`）。
- **防缓存与工作区**：所有调用统一加 `python -B` 防生成 `__pycache__`；所有中间/快照 JSON 统一生成在**目标工程目录**下，**严禁写入 `$S`**；同路径二次覆盖输出传 `--overwrite`。
- **首次连 EDA 异常**：保持嘉立创 EDA 桌面端打开且不要关闭用户会话；`cli_client.py health` 失败先读 `cli-runtime.md`。
- **统一退出码**：`0` = 无硬阻断（允许 WARN / `--baseline` 零新增）；`1` = 硬违例（BLOCK）；`2` = 缺声明/缺证据/输入非法/CLI 异常（BLOCKED / NEEDS_EVIDENCE）。

| 配置 / 交接 JSON | 官方模板路径 | 用途说明 |
| :--- | :--- | :--- |
| `process.json` | `$S/assets/process.template.json` | 工艺声明（`layers`、`copper_oz` 必填，内层铜厚用 `inner_copper_oz`） |
| `chips.json` | `$S/assets/chip-card.template.json` | 10 维芯片特性卡与替代料核对输入 |
| `placement-rules.json` | `$S/assets/placement-rules.template.json` | `near`/`apart` 块级布局距离约束 |
| `power-widths.json` | `$S/assets/power-widths.template.json` | 电源网络最小线宽与过孔规则 |
| `extra-measurements.json` | `$S/assets/extra-measurements.template.json` | 人工实测补充项（用于复核与台账） |

> 注：`inner_copper_oz` 是 `process.json` 中的字段，**不是** `hw_calc.py` 的命令行参数；算内层走线载流时在 `hw_calc.py trace-width` 中传 `--layer internal --copper-oz 0.5`。其余意图 JSON（`sch_conn.json` / `pcb_intent.json` 等）结构见 `deterministic-assist.md` 或对应脚本 `--help`。

## 1. 确定性硬件计算、走线顶点辅助、芯片守卫与规范自检（离线）

```bash
python -B $S/scripts/hw_calc.py trace-width --current 2.0 --temp-rise 10 --copper-oz 1 --length-mm 100 --round-trip --max-drop-v 0.05
python -B $S/scripts/hw_calc.py route-path --x1 10 --y1 10 --x2 25 --y2 18 --pad-a-exit 0.8 --pad-b-exit 0.8 --chamfer 1.2
python -B $S/scripts/hw_calc.py fanout-gap --kind bend --x 0.5 --y 0.25 --width 0.15 --gap 0.15
python -B $S/scripts/hw_calc.py i2c-pullup --vdd 3.3 --cb-pf 100 --mode fast
python -B $S/scripts/hw_calc.py ldo-thermal --vin 12 --vout 3.3 --iload 0.15 --rja 90 --tamb 50
python -B $S/scripts/hw_calc.py buck-inductor --vin-max 24 --vout 5 --iout 1.0 --fsw-khz 500 --ilim-max 2.5
python -B $S/scripts/hw_calc.py boost-inductor --vin-min 5 --vout 12 --iout 0.5 --fsw-khz 500 --ilim-max 3.0
python -B $S/scripts/hw_calc.py tvs-chain --vin-max 15 --vrwm 15.5 --vbr-min 16.7 --vc-max 24.4 --ic-abs-max 28
python -B $S/scripts/hw_calc.py via-current --current 2.0 --drill-mm 0.3 --plating-um 20 --barrel-model internal
python -B $S/scripts/hw_calc.py bulk-cap --i-peak 0.5 --duration-us 10 --cap-uf 100 --esr-ohm 0.05 --max-drop-v 0.1
python -B $S/scripts/hw_calc.py clearance --voltage-peak 48 --coating coated --actual-gap-mm 0.2
python -B $S/scripts/chip_guard.py check --chips chips.json --process process.json
python -B $S/scripts/chip_guard.py compare-sub --orig orig.json --sub sub.json
python -B $S/scripts/spec_check.py --validate-data
```

## 2. 原理图确定性排版/连线/预期网表对账 + 版面体检与 SCH↔PCB 同步守卫

迭代改图传 `--baseline` 零新增退 `0`；二次写入同路径 JSON 传 `--overwrite`：

```bash
python -B $S/scripts/sch_builder.py read-pins --out sch_pins.json --overwrite
python -B $S/scripts/sch_builder.py plan-layout --intent sch_intent.json --pins sch_pins.json --json-out sch_layout.json --overwrite
python -B $S/scripts/sch_builder.py route-connections --pins sch_pins.json --connections sch_conn.json --expected batch.json --json-out sch_route.json --overwrite [--apply]
python -B $S/scripts/sch_builder.py verify-netlist --expected expected_netlist.json --live --json-out netlist_verify.json --overwrite
python -B $S/scripts/sch_builder.py move-cluster --pins sch_pins.json --refs U2,R3,C4 --dx 100 --dy 0 [--apply]
python -B $S/scripts/sch_snapshot.py --out sch_netlist.json --overwrite
python -B $S/scripts/sch_wire_guard.py page.esch2
python -B $S/scripts/sch_net_groups.py sch_netlist.json groups.json
python -B $S/scripts/schematic_aesthetics_guard.py --json-out sch_aesthetics.json --overwrite [--baseline prev.json]
python -B $S/scripts/sch_pcb_sync_guard.py [--board <板名> | --all-boards] [--baseline-erc prev_erc.json] --json-out sch_pcb_sync.json --overwrite
```

> 注：`sch_net_groups.py` 第一个参数须为原理图网表 JSON（可由 `sch_snapshot.py` 导出），**不可**传入 PCB 的 `board.json`。

## 3. PCB P1 规则尺子直读 + 全板快照 + 确定性布局/扇出/八方向寻路 + 守卫/预览/泪滴/DRC + 修复顾问

```bash
python -B $S/scripts/cli_client.py health
python -B $S/scripts/rules_check.py --live --process process.json --save-config rules.json --json-out p1_rules.json --overwrite
python -B $S/scripts/pcb_routing_guard.py snapshot --out mech_baseline.json --overwrite
python -B $S/scripts/pcb_routing_guard.py snapshot-board --out board.json --overwrite
python -B $S/scripts/pcb_placer.py solve --board board.json --intent pcb_intent.json --rules placement-rules.json --candidates 5 --json-out place_plan.json --overwrite [--apply]
# 仅两层同级普通双端贴片网。job.json 示例见 design-practice.md 第 4 节
python -B $S/scripts/route_trials.py --board board.json --job job.json --json-out trials.json
python -B $S/scripts/pcb_escape.py --board board_checked.json
python -B $S/scripts/pcb_router.py fanout --board board_checked.json --pads ic_pads.json --side right --width-mil 6 --gap-mil 6 --json-out fanout_plan.json --overwrite [--apply]
python -B $S/scripts/pcb_router.py route --board board.json --nets SPI_CLK,SPI_MOSI --layers 1,2 --ripup --json-out route_plan.json --overwrite [--apply]
python -B $S/scripts/pcb_routing_guard.py verify-frozen --baseline board_v0.json --current board.json --mutable-nets <变动网> --mutable-comps <变动件> [--allow-low-speed-adjust]
python -B $S/scripts/pcb_routing_guard.py check-overlaps --input board.json
python -B $S/scripts/pcb_routing_guard.py audit-all --input board.json --baseline mech_baseline.json [--with-jlc-dfm --placement-rules placement-rules.json --power-rules power-widths.json] --json-out pcb_audit.json --overwrite
python -B $S/scripts/pcb_routing_guard.py check-routing --input board.json --json-out routing.json --overwrite [--only-nets 5V --baseline prev.json --exempt-nets RF_ANT --allow-right-angle]
python -B $S/scripts/pcb_routing_guard.py render-svg --input board.json --out board_preview.svg
python -B $S/scripts/pcb_track_compare.py <target.json> <live.json>
python -B $S/scripts/pcb_pair_chain.py <board.json> <net_p> <net_n>
python -B $S/scripts/pcb_teardrop.py add --manifest <out_manifest.json> [--input board.json --dry-run]
python -B $S/scripts/drc_check.py [--baseline prev_drc.json] --json-out drc.json --overwrite
python -B $S/scripts/repair_advisor.py --pcb-audit pcb_audit.json --drc drc.json --board board.json --json-out repair_actions.json --overwrite
```

> 注：`pcb_teardrop.py add --manifest <out_manifest.json>` 中的 `--manifest` 是**输出**清单路径（供后续 `remove` 撤回使用），无需提前手写。

## 4. 制造导出、嘉立创 DFM 实测、L2 门禁与本地封存

Gerber / BOM / CPL 与 `--bind` 产物须位于目标工程目录内；`jlc_dfm_check.py run` 默认产出 `<out-dir>/dfm-result/dfm.zip`：

```bash
python -B $S/scripts/workflow.py init <工程目录> --apply
python -B $S/scripts/workflow.py plan --task list
python -B $S/scripts/jlc_dfm_check.py run --from-eda --out-dir <工程目录/dfm-check> --board-json board.json --json-out <工程目录/dfm-check/dfm_summary.json> --overwrite
python -B $S/scripts/jlc_dfm_check.py inspect <工程目录/dfm-check/dfm-result/dfm.zip> --board-json board.json --category hole_on_pad,line_stub --severity ALL --json-out <工程目录/dfm-check/dfm_inspect.json> --overwrite
python -B $S/scripts/export_gerber.py --out <工程目录/gerber.zip>
python -B $S/scripts/gerber_guard.py <工程目录/gerber.zip> --structure-only
python -B $S/scripts/export_bom_cpl.py --out-dir <工程目录> --prefix <名>
python -B $S/scripts/bom_cpl_guard.py check --bom <工程目录/b.csv> --cpl <工程目录/c.csv> --gerber <工程目录/gerber.zip>
python -B $S/scripts/workflow.py confirm <工程目录> --gate G1 --choice 1 --user-reply "<用户原话>" --bind process.json
python -B $S/scripts/release.py <工程目录> --version V1.0 --gerber <工程内.zip> --bom <工程内.csv> --cpl <工程内.csv> [--apply]
```
