# 确定性求解与轻量模型闭环工作流

## 目录

1. [核心原则：逻辑与几何解耦](#1-核心原则逻辑与几何解耦)
2. [原理图 5 步连接复核](#2-原理图-5-步连接复核)
3. [PCB 5 步确定性布局布线闭环](#3-pcb-5-步确定性布局布线闭环)
4. [报错翻译与小步自愈闭环](#4-报错翻译与小步自愈闭环)
5. [离线实操](#5-离线实操)

---

## 1. 核心原则：逻辑与几何解耦

先按 `design-practice.md` 选择布局、功能链和验收目标。模型负责电路意图、约束与取舍。脚本读取几何、搜索候选并检查声明范围。

- 以下分阶段执行。先查输入、输出和状态，勿整段复制。PASS 仅指脚本已核项目。网表不证明功能，寻路不证明回流。示例参数需替换为本板规则。
- 只有写入在授权范围内、对象及版本未变、候选已复核时，才在同一组求解参数下按需使用 `--apply`。该选项会重新计算并写入，不能直接消费已审报告。原理图和 PCB 连线均是新增图元，不会替换旧线。切勿重复叠写。每步保存后用新文件名回读，核对候选与实际差量，不符先停写并查明原因。

---

## 2. 原理图 5 步连接复核

禁止手算导线坐标 `(x1, y1, x2, y2)` 或猜测符号引脚偏移；按以下顺序逐段推进：

1. **先声明预期网表（`expected_netlist.json`）**：在画线前先把每个网络的预期引脚列表写成 JSON（如 `{"3V3": ["U1.1", "C1.1"], "SPI_CLK": ["U1.5", "J1.2"]}`）。
2. **回读真实 BBox 与引脚端点**：
   ```bash
   python -B $S/scripts/sch_builder.py read-pins --out sch_pins_before.json
   ```
3. **模块化零重叠布局**（主件居中、外围件按 `left`/`right`/`up`/`down` 挂靠，自动装箱不超图框）：
   ```bash
   python -B $S/scripts/sch_builder.py plan-layout --intent sch_layout_intent.json --pins sch_pins_before.json --json-out sch_layout_plan.json --overwrite
   # 复核 0 重叠、0 超框后落图（并重新 read-pins 刷新真实引脚坐标）
   # 如需模块框，授权落图时可加 --draw-frames
   python -B $S/scripts/sch_builder.py read-pins --out sch_pins.json
   ```
4. **按 Pin ID 自动正交避障连线**（自动沿引脚朝外直出 Stub、长距自动转 0° 网络标签、电源旗朝上、地旗强制 `Ground` 朝下）：
   ```bash
   python -B $S/scripts/sch_builder.py route-connections --pins sch_pins.json --connections sch_conn.json --expected batch.json --json-out sch_route_plan.json --overwrite
   # 本批精确声明见下方 batch.json。旧图主动接入既有线组应另核接点。
   ```
5. **Golden Netlist 对账 + 美观守卫双门禁**（零断线、零分裂、零串网才算通过）：
   ```bash
   python -B $S/scripts/sch_builder.py verify-netlist --expected expected_netlist.json --live --json-out netlist_verify.json --overwrite
   python -B $S/scripts/schematic_aesthetics_guard.py --json-out sch_aesthetics.json
   ```
- **局部微调铁律**：需要移动已连线模块时，禁止单独移动单个器件，优先整簇同步平移。先用 read-pins 重新读取 fresh_pins.json，再检查跨边界导线。
  ```bash
  python -B $S/scripts/sch_builder.py move-cluster --pins fresh_pins.json --refs U2,R3,C4 --dx 100 --dy 0 --json-out move_plan.json
  ```

本批独立声明 `batch.json`，逐脚核实后再画。后续 `verify-netlist` 使用含完整成员的预期网表，勿把下面的局部示例当作整网。

```json
{"3V3":["U1.1","C1.1"],"GND":["U1.2","C1.2"],"SPI_CLK":["U1.5"],"SW_NODE":["U1.3","L1.1","D1.2"]}
```

### 最小连接意图模板（`sch_conn.json`）

```json
{
  "stub_len": 20,
  "max_direct_dist": 360,
  "power": [{"pin": "U1.1", "net": "3V3"}, {"pin": "C1.1", "net": "3V3"}],
  "gnd": [{"pin": "U1.2", "net": "GND"}, {"pin": "C1.2", "net": "GND"}],
  "labels": [{"pin": "U1.5", "net": "SPI_CLK"}],
  "connect": [{"net": "SW_NODE", "force_direct": true, "pins": ["U1.3", "L1.1", "D1.2"]}]
}
```

---

## 3. PCB 5 步确定性布局布线闭环

严格遵守 PC-01（护孔）、PC-08（0 重叠才画线）、PC-09（永不调用客户端自动布线接口）、PC-10（先孔后线）与 BR-03（分批写入）：

1. **一次快照建基线**：
   ```bash
   python -B $S/scripts/pcb_routing_guard.py snapshot --out mech_baseline.json
   python -B $S/scripts/pcb_routing_guard.py snapshot-board --out before.json
   ```
2. **Best-of-N 约束布局求解**（自动避开机械孔、锁定固定件、优化 `near`/`apart` 与鼠线 HPWL）：
   ```bash
   python -B $S/scripts/pcb_placer.py solve --board before.json --intent pcb_intent.json --rules placement-rules.json --candidates 5 --json-out place_plan.json --overwrite
   # 确认 0 重叠、0 越界、0 规则违例后写回并刷新快照
   # 布局变更后再进行下一步，保留初始快照
   python -B $S/scripts/pcb_routing_guard.py snapshot-board --out board.json
   python -B $S/scripts/pcb_routing_guard.py check-overlaps --input board.json
   ```
3. **密脚 IC 先同步成束扇出**（`pitch <= 0.5 mm` 先锁定阶梯扇出，防止后续主干封死相邻焊盘）：
   ```bash
   python -B $S/scripts/pcb_router.py fanout --board board.json --pads ic_pads.json --side right --width-mil 6 --gap-mil 6 --json-out fanout_plan.json --overwrite
   ```
4. **同级普通双端网试排**。按 `design-practice.md` 第 4 节准备 job.json。关键组专门规划。一般多端网须先核实最小生成树是否符合拓扑。`--ripup` 仅调整本批顺序，不会拆除旧铜。
   ```bash
   python -B $S/scripts/route_trials.py --board board.json --job job.json --json-out trials.json
   ```
5. **总验收闭环**：
   ```bash
   python -B $S/scripts/pcb_routing_guard.py snapshot-board --out after.json
   python -B $S/scripts/pcb_routing_guard.py audit-all --input after.json --baseline mech_baseline.json --json-out pcb_audit.json
   python -B $S/scripts/drc_check.py --json-out drc.json
   ```

---

## 4. 报错翻译与小步自愈闭环

同一板、同一版本的多项问题可交给 `repair_advisor.py`。只给已有报告。先看 `focus`，定位一个问题，写出能验证的原因，先在副本做最小修改，再照 `recheck` 取新证据。小上下文加 `--max-items 1`，仅截断展示，不改变总数。

- `unverified` 包括跳过的检查和已识别的几何覆盖缺口。检查未提供的报告、时序及实铜状态需按任务另列。退出 0 只表示输入范围内无已解析阻断，不能把跳过或未提供的检查说成通过。
- 退出 1 先处理网表与冻结边界，再看布线与版面。若同一对象重复报错，先检验是否读错版本、单位、旋转、网络或约束。不要重复写同一条命令，不为消除报错擅自解锁、放宽间距、改预期或补地孔。
- 退出 2 先核报告类型与完整性。`--pcb-audit` 用 audit-all 或单项检查报告。试排 JSON 只看各候选的 state 和 reason。`--sch-aesthetics` 用单页或多页版面报告。原生 ERC、DFM 等按既有分工处理。
- 换模型或中断后，只先交接“版本与对象、原始约束、剩余阻断及未测项、已尝试动作与前后差量、下一条复验命令”。执行者以实际报告为准。

```bash
# 原理图侧修复菜单
python -B $S/scripts/repair_advisor.py --netlist-verify netlist_verify.json --sch-aesthetics sch_aesthetics.json --json-out sch_actions.json --overwrite
# PCB 侧修复菜单（传入 board.json 自动把 DRC 坐标反查至最近器件）
python -B $S/scripts/repair_advisor.py --pcb-audit pcb_audit.json --drc drc.json --board board.json --json-out pcb_actions.json --overwrite
```

## 5. 离线实操

只在评估模型或技能时使用。出题者在新目录生成合成练习。受测者只看 task.md、题面输入、技能和允许的离线工具，不读评分器、参考答案或旧解。不给真实工程，不连接 EDA。评分由出题者单独运行。例中 761 是题号，可改。

```bash
python -B "$S/tools/design_drill.py" make drill_761 --seed 761
# 受测者提交文件后，在同一技能版本、同一 Python 环境评分
python -B "$S/tools/design_drill.py" grade drill_761 --seed 761
```

记录模型版本、题号、八项明细和是否需要提示。原题比较模型，换题验证是否照抄。重点检查端头反向、候选代价和假通过。缺文件、生成失败或篡改题面需重查，不能当成通过。重新计算用于核对结果一致性，不能证明实际调用过程。该练习只覆盖小型合成任务，未测真实选型、电路裕量、复杂布局、实铜和实物。满分不扩大写入权限。
