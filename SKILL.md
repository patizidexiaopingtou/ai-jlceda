---
name: ai-jlceda
description: 嘉立创 EDA 专业版硬件工程与电路设计。当需要绘制或评审原理图、选型和成本分析、调整 PCB 布局布线、验证差分对和等长时序、接手半成品、复核制造文件或回板调试时使用。支持 JLCEDA / EasyEDA Pro 内置 CLI、ERC、DRC、BOM、Gerber、DFM、EMC 和离线验证。
license: MIT
metadata:
  compatibility: Python>=3.8 (optional Shapely 2 for copper graph). Offline calculators, chip/schematic/PCB guards need nothing else; EDA-connected scripts use ONLY the built-in CLI of JLCEDA/EasyEDA Pro >=4.1.70 (no Node, no extension, no gateway/Bridge).
  version: "0.86"
  status: beta
  data_site: jlc.com
  data_retrieved: "2026-10-30"
---

# 硬件设计与嘉立创 EDA

按用户要求交付设计、修复、评审或制造文件。先辨认任务范围、不可变接口、允许变更和验收目标。用实测结果、器件原厂资料、实际板厂工艺与项目约束做判断。示例数值、分期、建议顺序、工具选择和审美偏好可调整。若历史文档与本页冲突，以本页对适用范围的说明为准。

**虚拟整板训练**　明确给出 1 mm 网格和虚拟焊盘的合成题，先读[整板训练](references/grid-practice.md)。独立选型并写 draft.json，直接运行 python -B "$S/scripts/grid_plan.py" draft.json trial，核看输出后用 scripts/grid_verify.py 复查。不必自行重写寻路器。真实工程有芯片卡与手册时按同页末尾用 scripts/constraint_draft.py 生成待核约束。

**已有 task.json 的离线设计包**　仅当含 board、revision、goal 且匹配[续做与复核](references/design-run.md)时，运行 python -B "$S/scripts/design_run.py" 包目录。中断重用同一命令。先看各阶段 summary、当前 next 和对应文件。只比较同预算合规候选，未计分项另验。REVIEW 不授权写板。已有明确派工命令时遵循任务单。

**离线小任务优先**　已有快照和任务单，只做原理图模块、上下电时序、电气复核、手册提取、接线、自动规划与局部重排、单件或多器件布局比较、重铺后对层参考铜复核、普通网试排或报告诊断时，直接读[离线执行步骤](references/offline-steps.md)，按对应分支操作。有 windows 的直接用 `scripts/board_planner.py`，见[整板盘点与局部重排](references/board-planning.md)。输入齐备时无需扫描工具目录或读求解器源码。用户边界和下方分工照常适用。

### 画图、重排或优化时先做

先读[原理图与 PCB 实操](references/design-practice.md)的当前环节。原理图先做一路样板，独立列出应连与禁止并网的脚，按引脚顺序摆件。PCB 先读[焊盘出口与电气禁走区](references/electrical-routing.md)。普通贴片从端头居中直出，禁止侧出和无关线从器件下方穿过。核实方向、禁走层和回流后试走瓶颈，再铺开。比较原状和可行候选，逐网说明改善、代价和未测项。不要按总线长或 DRC 单项决定。两层普通双端网可用 `scripts/route_trials.py` 离线试排。比较单件位置和旋转、复现失败或套用原理图双通道样板时，读[局部布局和样板](references/layout-practice.md)。多件联动试放、预留通道或重铺后复核时读[模块布局和对层参考铜](references/module-routing.md)。提取原厂约束、复核热回路、去耦、晶振和分区时读[芯片专项电气复核](references/electrical-review.md)。搭建外围电路、检查通断电或逐脚核对时读[原理图模块与工况](references/schematic-modules.md)。受派任务按指定范围和命令执行。

### 收到派工先读这里

- **副模型**收到任务单，先按其中的角色、边界、目录和唯一命令执行。无需重读全流程、扫描项目、重新选模型或另行派工。资料不全只报缺项，任务单与用户授权冲突时以用户授权为准。
- **主模型**处理 DFM 派工时用 `scripts/dispatch.py` 一次派发一块板，指定的 OpenCode 副模型实际运行 DFM。优先复用同版原始报告，验收已有任务用 `scripts/result_guard.py`。受派副模型只执行任务单里的 work。见[派工速查](references/dfm-handoff.md)。
- 分工、续做、增量复核或排错时按需使用[协同工具](references/coordination.md)。正式交付全检。
- 其他任务也只给四项信息。目标写明对象与验收标准，边界写明可读可写范围，命令给出现成工具与参数，回传限定为结果、证据路径与阻塞。派工前由主模型确认输入文件存在，执行后核对实际工具事件。

### 本机分工优先级

以用户最新分工为准。以下约定优先于 L0 单模型、宿主降级和各阶段的脚本运行示例。

- **主模型**负责电路意图、复杂布局布线、风险裁决、工程写入和最终验收。常规批处理、批量检索、报告对比和长日志整理优先交给用户指定的经济模型。主模型只读取摘要和有争议的原始证据。
- **DFM 全流程交给 OpenCode 的 DeepSeek V4.1 Flash Eco**，包括单板、复跑、已有报告解析、坐标定位、异常恢复和多板汇总。首选已核实的 `opendisgn/deepseek-v4.1-flash-eco-1214`。先用 `opencode models` 核对标识。若当前就是已受派的执行模型，直接调用技能脚本，不再委派。
- 主模型不操作 DFM 客户端，不运行 DFM 检查或解析脚本，不用桌面工具补点按钮。超时、脚本错误、模型不可用或用户说“继续”均不构成接管授权。仅在用户明确改变分工时才切换。遇阻先让原执行者恢复，主模型继续独立设计工作并报告具体阻塞。
- 派工和验收见[主副协同规范](references/model-collaboration.md)。工程写入见[写入复验](references/write-verification.md)。长任务等待完成事件，避免反复读取全量日志或重复检查相同输入。

## 执行模式（单模型 / 主副协同）

- **L0 局部任务**（不含已指定分工的任务）：默认**单模型**直出，不询问、不派发子代理。
- **L1 / L2 复杂或跨阶段任务**：若本就需在 Phase 0（见 [全流程 SOP](references/universal-workflow.md)）确认任务范围或工艺声明，可顺带合并轻问 1 句是否选用**① 单模型**或**② 主副协同**；若目标明确且无需反问，由主模型按上下文体量与宿主能力自主静默调度（用户也可随时显式指定偏好）。协同支持 **Level 1 只读采集/确定性几何扫描** 与 **Level 2 主模型定规格→副模型异步出码→主模型审阅落盘**，严禁把开放式多线空间权衡、电路意图裁决或未审 `--apply` 丢给副模型；启用前必读 [主副协同规范](references/model-collaboration.md)。
- **宿主降级**（仅限未指定执行者的任务）：支持子代理或外部 CLI（如 `opencode` 经济档模型）时按主副协同分工；不支持异构指定时仍可用同模型只读子代理做上下文隔离（严禁自造模型名）；完全无子代理能力时静默回退单模型。

## 按当前问题选入口

按当前子步骤先读最直接的 **1–2 篇**核心文档，跨阶段或强耦合任务按依赖链渐进补齐，避免开局一次性全量加载无关手册。调用脚本以 [全量命令速查](references/commands-cheatsheet.md) 或对应文档为准，**严禁猜测脚本名与参数**。

| 原子任务 | 先解决什么 | 按需阅读 |
|---|---|---|
| 任务分级（L0/L1/L2）、双轨分诊与 Phase 0–6 / G1–G5 SOP | 明确分级、Phase 0 定界/基线与阶段门禁衔接 | [全流程 SOP](references/universal-workflow.md) |
| 接手旧工程、版本对比与台账复用 | 定位目标板与基线，分辨已验结论、遗留问题与重验条件 | [旧板恢复](references/revision-recovery.md) · [验证台账](references/verification-ledger.md) |
| 器件选型、芯片特性与替代料 | 明确工况、裕量、封装后缀、表面处理禁令与装配代价 | [芯片与替代](references/chip-characteristics.md) · [库与选型](references/library-selection.md) |
| 原理图分页、图框与确定性连线 | 声明预期网表、回读真实引脚、零重叠装箱与自动正交连线 | [分页与图框](references/schematic-layout.md) · [确定性闭环](references/deterministic-assist.md) |
| 原理图电气评审 | 审电源域、跨页边界、复位/倒灌、保护与接口约束 | [电气评审](references/schematic-review.md) |
| 继电器、跨页驱动与旧图接线 | 核对旋转/镜像、驱动通道、续流极性及独立引脚分组串网 | [继电器复核](references/relay-schematic.md) |
| PCB 叠层、分区布局与约束求解 | 锁机械孔/板框、分电源与敏感区，跑零重叠布局求解 | [布局与叠层](references/pcb-placement.md) · [确定性闭环](references/deterministic-assist.md) |
| PCB 布线顺序、工艺规则与丝印 | 先定 P1 规则尺子、关键环与最难通道，核查丝印与泪滴 | [布线顺序](references/routing-priorities.md) · [工艺与丝印](references/pcb-rules.md) |
| 电源路径、无线天线、网口与外接 USB | 按真实电流、传输线参考地、空洞/禁铺区与废弃分支核查 | [电源与无线复核](references/power-rf-audit.md) |
| 差分对、等长与特殊布线 | 引脚定通道、时序定分组，先拓扑与回流再按预算补偿 | [接口与时延](references/interface-constraints.md) |
| 跨版本与制造层只读交叉核验 | 以实际活动板为基线，交叉核对端口、屏蔽、装配与回流 | [交叉核验](references/review-crosscheck.md) |
| EDA 内置 CLI、API 签名与单位 | 核对本机版本、渐进查 API 签名、单位与返回值契约 | [CLI 运行](references/cli-runtime.md) · [接口速查](references/api-map.md) · [单位与 ID](references/units-and-ids.md) |
| 嘉立创 DFM 实测与 PCB/SMT 规则 | 由指定副模型运行/解析 DFM、反查位号、区分真红项与误报豁免 | [嘉立创 DFM](references/jlc-dfm.md) · [PCB 规则](references/jlc-dfm-pcb-rules.md) · [SMT 规则](references/jlc-dfm-smt-rules.md) |
| Gerber / BOM / CPL 导出与对账 | 工程目录内导出并复核结构、板厂工艺与三方一致性 | [Gerber 导出](references/gerber-export.md) · [BOM/CPL](references/bom-cpl.md) |
| L2 阶段签审、回板 Bring-Up 与 ECO | 原话门禁留痕、冷态查短/限流上电与 ECO 改版闭环 | [阶段确认](references/stage-approvals.md) · [回板及 ECO](references/bringup-and-eco.md) |
| 全量离线与内置 CLI 脚本命令及 JSON 模板 | 按四阶段复制精确命令、PowerShell 写法与 `assets/` 模板索引 | [全量命令速查](references/commands-cheatsheet.md) |

## 决策层次与红线

1. **事实与边界**：保留用户明确保留的层数、机械、引脚、已验功能和成本目标。变更须在授权内，严禁为清零报错而放宽真实设计规则、隐藏问题或擅改网表。高压、电池、功能安全和认证结论须有相应证据；缺工艺声明或关键证据时仅暂停依赖它的动作并标明影响范围。
2. **任务分级**：`L0` 局部编辑聚焦受影响对象；`L1` 设计或评审覆盖相关依赖并可用 `--baseline` 做零新增增量验收；`L2` 制造封存才启用完整 G1–G5 流程。工作流签审只记真实用户原话，禁止编造或绕过撤销。
3. **证据复用**：接手工程先查验证台账与变更记录，区分“旧版已验证 / 新版沿用 / 新版已测”，不把旧版实测直接外推为新版通过，也不因缺台账停工。

## 落图与验证铁律

- **写前定界与护孔**：写前核对工程 `projectId`、板名和文档 UUID，留可恢复快照与原始 ERC/DRC；多板工程不按页签名猜测。处理旧线先识别锁定物、孔槽、铜皮与功能地孔，用 `verify-frozen` 守护非目标区。
- **原理图 ↔ PCB 同步红线**：动原理图先用 `scripts/sch_pcb_sync_guard.py` 对账器件、引脚、网络和采购字段；核实差异前不得盲导，遇到 `DO_NOT_IMPORT_TO_PCB` 禁止调用整板导入（隔离差异后仍可推进无关且可验证的路径）。外接替代内置模块时同步撤除废弃分支并核对生产文件，见 [电源与无线复核](references/power-rf-audit.md#外接-usb-替代内置模块)。
- **确定性求解与自主建模并行**：**禁止未经回读或求解的凭空手猜坐标与物理量**。常规原理图与 PCB 优先走 `scripts/sch_builder.py`、`scripts/pcb_placer.py` 与 `scripts/pcb_router.py`；当遇到异形铜皮、蛇形等长、复杂寄生参数建模等超出内置脚本边界的需求时，**允许并鼓励主模型基于回读快照自主编写离线 Python 几何/物理求解脚本**，经碰撞/守卫与回读校验后落盘。大批量、跨层或坐标混杂报错优先经 `scripts/repair_advisor.py` 聚类，先看 `focus` 和 `unverified`，先修一处并复验。轻量模型训练与换模型自测见[离线实操](references/deterministic-assist.md#5-离线实操)。少量因果清晰的孤立违例或需架构级重构时由主模型直接修正。写入前比对实时版本，失败或超时先回读状态防重复写入。
- **铺铜、回读与 DFM 豁免**：核实持久化并重铺受影响铜区；非敏感区域充分铺铜以强化回流与散热，高阻模拟、高压爬电、精密阻抗与 RF 敏感区按物理与安规第一性原理主动挖空或用显式禁铺区声明，并实测双面有效落铜。改线后用 `scripts/pcb_track_compare.py` 回读排重，双层差分先跑 `scripts/pcb_pair_chain.py`。DFM 提示须区分真实制造缺陷与合法工程设计（GND 缝合/EPAD 散热孔、板边接口、RF 结构），通过 `--waivers` 留痕豁免，严禁为清零告警盲删有效设计。

## 工具边界

内置 CLI 静态保护拦截下单、客户端自动布线（PC-09：`autoRouting` / `startAutoRouting`）和不稳定导出接口；自主离线优化不受限。**任何情况下永不自动下单、永不对外上传设计数据**，且不关闭用户会话；遇到自动布线或代下单请求时直接拒绝，并给出合规替代路径（离线求解/局部改图 + 本地导出封存由用户自行上传下单）。详见 [能力边界](references/capabilities.md) 与 [资料来源](references/spec-provenance.md)。

## 高频离线计算与全量命令

常规离线脚本使用 Python 3.8+ 标准库，铜面拓扑重建另需 Shapely 2，统一加 `-B` 防生成 `__pycache__`；运行前按平台设 `$S` 为当前 `SKILL.md` 所在根目录（PowerShell: `$S = "<skill-root>"`；Bash: `S="<skill-root>"`），配置模板见 `$S/assets/*.template.json`。以下为高频离线计算入口，完整 4 阶段命令行与模板索引见 [全量命令速查](references/commands-cheatsheet.md)：

```bash
python -B $S/scripts/hw_calc.py trace-width --current 2.0 --temp-rise 10 --copper-oz 1 --length-mm 100 --round-trip --max-drop-v 0.05
python -B $S/scripts/hw_calc.py route-path --x1 10 --y1 10 --x2 25 --y2 18 --pad-a-exit 0.8 --pad-b-exit 0.8 --chamfer 1.2
python -B $S/scripts/hw_calc.py fanout-gap --kind bend --x 0.5 --y 0.25 --width 0.15 --gap 0.15
python -B $S/scripts/hw_calc.py ldo-thermal --vin 12 --vout 3.3 --iload 0.15 --rja 90 --tamb 50
python -B $S/scripts/hw_calc.py tvs-chain --vin-max 15 --vrwm 15.5 --vbr-min 16.7 --vc-max 24.4 --ic-abs-max 28
```

## 统一退出码与放行边界

- **全脚本统一退出码**：`0` = 声明范围内无硬阻断（允许 WARN；`--baseline` 增量模式为零新增阻断）；`1` = 检出硬违例（BLOCK）；`2` = 缺声明/缺证据/输入非法/CLI 异常（BLOCKED / NEEDS_EVIDENCE）。
- 退出码 `0` **不代表电路正确，也不代表可直接量产**；C 编号实物匹配需以板厂下单页为准；本 skill 不替代实机测试、专业电磁/热场仿真与官方认证。
