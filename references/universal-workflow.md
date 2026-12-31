# 资深硬件工程师全流程实战 SOP（先干什么 → 怎么干 → 怎么验）· R2

> **DFM 执行者约定**　先按 《主副协同规范》 分派。下文所有 DFM 命令均由已指定的副模型执行。主模型只验收证据，超时不接管。用户明确另有安排时按其要求执行。

> 面向真实硬件研发全生命周期，统一整合 **L0/L1/L2 三档任务分级** 与 **双轨接手分诊（轨道 A：从零新板 / 轨道 B：接手已有旧板排错改版）**。核心铁律：**每一阶段只在前一阶段硬门禁全绿后才进入下一步；绝不靠猜尺寸、自动布线或单一 DRC=0 草率放行。** 不含：自动下单、外部上传、实机仪器操作与官方安规/EMC 认证。

## 目录

1. [三档任务分级与双轨接手分诊](#1-三档任务分级与双轨接手分诊)
2. [六阶段实战 SOP（先干什么 → 怎么干 → 怎么验 → 不过怎么退）](#2-六阶段实战-sop先干什么--怎么干--怎么验--不过怎么退)
3. [G1–G5 门禁交接速查与状态机](#3-g1g5-门禁交接速查与状态机)

---

## 1. 三档任务分级与双轨接手分诊

- **高风险安全域先行拦截**：涉及高压市电（`>60V DC` / `>30V RMS AC`）、锂电/BMS 储能、医疗/车规/航空、特种设备（电梯/塔机联锁）或官方 RF/EMC 认证，开篇标红声明须人工专家签审与实测认证，严禁自主宣称安规/认证放行（见 `bringup-and-eco.md`）。
- **三档任务分级（避免过度门禁）**：
  - **L0 局部编辑 / 单点计算**（改阻值、补下拉、局改几根线、单项公式算账）：直接操作 + 局部回读/增量 ERC 或 DRC，**不建** `chips.json`/`placement-rules.json`/`power-widths.json`，**不走** `workflow.py confirm`；**但只要改了已关联 PCB 的原理图，必须跑 `sch_pcb_sync_guard.py` 并按“同步触发矩阵”处理后才可动 PCB**。
  - **L1 单阶段评审 / 局部改板**（审原理图、修已有 PCB 重叠/DRC）：直达对应阶段，常规评审“假设先行 + 显式前提”，仅当存在对应敏感/大电流电路且进下阶段时按需产交接物；迭代改图/改线用 `--baseline`（零新增阻断退 `0`）。
  - **L2 完整制板与封存放行**：严格按 Phase 0–5 首尾衔接并执行 G1–G5 原话确认与 `release.py --apply`。
- **双轨接手策略**：
  - **轨道 A｜从零新板**：按 `Phase 0 → Phase 1 → Phase 2 → Phase 3 → Phase 4 → Phase 5 → Phase 6` 推进。
  - **轨道 B｜接手已有旧板排错 / 改版 / ECO（高频实战）**：**绝不未体检先改图！** 先只读采集原图 ERC + 网表 + `rules_check.py --live` 尺子 + `snapshot` 护孔 + `snapshot-board` + `audit-all` + `drc_check.py` → 锁死不可动结构基准（板框/安装孔/贴边接插件/带原装散热孔阵 QFN）→ 按 **修原理图功能错并清 `Netlist Error` → 去器件重叠过 `check-overlaps` → 清坏线/旧自动布线全手动重布 → `audit-all` + `drc_check.py` 七维收口** 逐层止血，严禁跳步。

---

## 2. 六阶段实战 SOP（先干什么 → 怎么干 → 怎么验 → 不过怎么退）

### Phase 0｜接手定界、工艺声明与现状基线（E1 / A2）

- **先干什么**：核对工程 `projectId` / 目标文档 UUID（防多窗口误写参考板）、触发高风险拦截、要求用户声明 `process.json`（`layers` 与 `copper_oz` 必填，绝不猜）。
- **怎么干**：跑 `cli_client.py health`（绝不关闭 `origin=user` 会话）；旧板立刻只读体检并跑 `pcb_routing_guard.py snapshot --out mech_baseline.json` 冻孔；未核对 API 一律查本机渐进 `doc api` 或参考 `api-map.md` 黄金范例。
- **怎么验证**：会话/工程标识核对无误；`process.json` 关键字段齐全；基线快照已落盘。
- **不过怎么退**：缺工艺声明、缺高风险证据或 CLI 异常 → 报 `BLOCKED / NEEDS_EVIDENCE` 停止追问，绝不臆测继续。

### Phase 1｜需求量化、芯片 10 维核查与物理算账（A1 / S1）

- **先干什么**：先把电气边界算死、把核心芯片隐藏致命特性摸透，**不把电气欠账带进原理图**。
- **怎么干**：工况评估（假设先行 + 显式前提）→ 对照原厂 datasheet 核 10 维特性（完整 MPN 后缀、引脚/EPAD、峰值电流/降额、I2C 撞址、表面处理禁令如磁敏禁 ENIG、Errata），L2/敏感板按需建 `chips.json` 跑 `chip_guard.py` → 载流/往返压降、I2C 上拉、LDO 结温、Buck/Boost 电感防饱和、TVS 钳位链、ESD 倒灌、晶振 $C_L$、并联过孔、储能压降与中压电气间隙全部走 `hw_calc.py`（禁心算）。
- **怎么验证**：`hw_calc.py` 与 `chip_guard.py`（含换料 `compare-sub`）均无 `BLOCK`。
- **不过怎么退**：裕量不足/热超限/工艺冲突 → 调方案或换料重算，绝不带病落图。

### Phase 2｜原理图落图/修错 → 分区版面整理 → 网表锁死（S2–S4 → G1 / G2）

- **先干什么**：先保电路功能与连接 100% 正确（杜绝绕过保护/限流器件、断连、异网短路），再按电路类型分色模块框隔开整洁排版，最后锁封装并同步 PCB 网表。
- **怎么干**：分批写入（器件 ≤12、导线 ≤15）；避开 4.1.128 坑（移件优先画布 `modify` 避 `SC-01`、选型传精确 MPN/C 编号 `SC-02`、跨页用 Net Port `SC-04`、整块搬移走两阶段隔离暂存 `SC-10`、删 >10 图元走 Source `remove` `SC-12`、清悬空 `_NETLABEL_` `SC-15`）；L1/L2 按需产出 `placement-rules.json` 与 `power-widths.json`；**关联 PCB 改线后同步 `$1N` 网名与 Fill 泪滴网名（`SC-06`/`SC-11`）并执行 `importChanges(undefined, true)`**。
- **怎么验证**：独立 eval 三参 `sch_Drc.check(false, false, true)` = 0；`schematic_aesthetics_guard.py` = 0 BLOCK；全板 `FootprintName`/`Add into BOM`/EPAD 完好；**关联 PCB 必跑 `sch_pcb_sync_guard.py` 退出码 `0`（`SYNC_OK`）**且 `drc_check.py` 零 `Netlist Error`。
- **不过怎么退**：有 ERC/美学 BLOCK/封装缺/网表或属性不一致 → 回 S2/S4 修复并重同步，未清零绝不进 PCB 布局布线。

#### 原理图变更 → 导入更新 PCB 强制触发矩阵与防毁板红线（SC-06 / SC-11 / SC-17）

| 原理图变更类型 | 是否必须先导入更新 PCB 再改 PCB | 强制执行动作与验收 |
|---|---|---|
| **① 增/删/替换器件，或更换封装** | **必须导入** | 先保原理图 ERC=0 → 跑 `sch_pcb_sync_guard.py` 核对只读 Diff → 执行 `pcb_Document.importChanges(undefined, true)` → 重新布局过 `check-overlaps` 后再布线 |
| **② 改引脚连接、增删/重命名网络、改差分对/网络类** | **必须导入** | 同上，导入后强制重建铺铜并清除孤网/死铜（`PC-03`），再局改走线 |
| **③ 仅改器件 `Value` / `Manufacturer Part` / 立创 C 编号 / `Add into BOM`** | **必须导入**（原生 DRC 常不报 `Netlist Error`！） | 必须执行 `importChanges(undefined, true)` 刷新 PCB 侧器件属性，防后续导出 PCB BOM/坐标贴错料，并用 `sch_pcb_sync_guard.py` 复核 0 差异 |
| **④ 删建无名导线仅致 `$1N` 自动网名重编号（拓扑未变）** | **须同步网名** | 按 `SC-06`/`SC-11` 同步 PCB `Pad`/`Line`/`Via`/`Arc`/`Fill`（含泪滴）旧网名→新网名 + `importChanges(undefined, true)` + 重建铺铜 |
| **⑤ 纯版面整理（模块框/文字/两阶段移线，拓扑与属性不变）** | **不应触发导入** | 改完跑 `sch_pcb_sync_guard.py` 断言 0 漂移；若检出漂移说明版面操作破坏了连线，须先修原理图而非盲目导入 |

> **防反向毁板导入硬红线（`SC-17`）**：调用 `pcb_Document.importChanges(undefined, true)` 前，**必须先运行 `sch_pcb_sync_guard.py` 确认原理图无悬空引脚/悬空导线 ERC（`CHECKFLOATPIN`/`SHOWFLOATING`/`SHOWDANDLING`）并核对只读 Diff**。若脚本报 `DO_NOT_IMPORT_TO_PCB`，**严禁执行导入**（否则会把 PCB 上既有正常网络清空），必须先修复原理图脱焊！

### Phase 3｜PCB 同步预检 → 定尺子 → 冻机械基线 → 零重叠分区布局（P0–P2 → G3）

- **先干什么**：**先过 P0 原理图↔PCB 同步硬门禁**，再拿到整板真实布线尺子并冻结机械孔，随后做全板零重叠分区布局——**未同步或布局没过门禁，严禁画第一根线或直接改 PCB**。
- **怎么干**：
  - **P0 先验同步**：在已有关联原理图的工程中，修改 PCB 前先运行 `sch_pcb_sync_guard.py`（退出码 `0` 方可直接改 PCB；若报 `IMPORT_CHANGES_REQUIRED` 且原理图 ERC=0，核对 Diff 后先 `importChanges(undefined, true)` 再动 PCB；若报 `DO_NOT_IMPORT_TO_PCB`，先回原理图修脱焊）。
  - **P1 先定尺子**：加载对应层数预设，执行 `rules_check.py --live --process process.json --save-config rules.json --json-out p1_rules.json`，通读输出的 **《P3 布线硬约束速查卡》**（锁定最小线宽、最严铜间距如双层 1oz `SMD Pad ↔ Track = 0.152mm/6mil`、过孔下限、全部已定义差分对与等长容差、铺铜热焊盘连接模式）；
  - **P2 冻孔零重叠布局**：`snapshot` 冻结机械孔 → 锁死板边接插件/固定件/带散热孔阵 QFN → 按“接口 → TVS 防护 → 电源/功率 → 模拟/传感器 → 数字 MCU → 去耦电容紧贴电源脚”分区，一律按**器件本体 + 外伸焊盘全包络**核距。
- **怎么验证**：`rules_check.py` 退出码 `0`；`pcb_routing_guard.py check-overlaps` **0 重叠、0 焊盘叠压、0 出板框（PC-08）**；按需 `check-placement` 0 BLOCK；`verify-holes` PASS。
- **不过怎么退**：重叠/越界/距离超限 → 调整布局重验，绝不带着重叠器件强行布线。

### Phase 4｜按约束规划布线与收尾（P3）

- 参考 routing-priorities.md 评估机械、局部回路、时序、电源和敏感网络，参考 interface-constraints.md 列出需成对和需分组核时的网络。紧耦合约束可以并行求解，保留可调整通道。
- 旧板先区分残铜、机械与热功能。目标区域内按授权调整，支持自主规划、离线搜索和经验证的补丁。PC-09 限定有问题的客户端接口。图元调用遇到 PC-10 的依赖时先建孔，再连接走线。
- 按风险选择局部或全板检查。必要时多次重铺确认真实回流和支线功能，最终核对实际飞线、孔、网表、规则与持久化。导入验证和生产放行使用各自的证据。

### Phase 5｜一次快照七维交叉总验收 → 制造导出与本地封存（P4 / M1–M3 → G4 / G5）

- **先干什么**：**绝不以单一 `DRC = 0` 放行！** 一次拉取全板快照，完成电气、结构/布局、布线/差分、载流、丝印与制造七维交叉验收。
- **怎么干与怎么验证**：
  1. `pcb_routing_guard.py snapshot-board --out board.json` 一次拉取全板统一快照；
  2. `pcb_routing_guard.py audit-all --input board.json --baseline mech_baseline.json [--with-jlc-dfm --placement-rules ... --power-rules ...]` 一键跑齐电气与结构守卫（`verify-holes` + `check-overlaps` + `check-placement` + `check-routing` + `check-diff-pairs` + `check-power-widths`；若后续用嘉立创 DFM 客户端复检，**加 `--with-jlc-dfm` 跳过与 DFM 冲突的离线丝印几何检查**）→ **全部已启门禁 `0 BLOCK`**，并逐项人工审阅 WARN（盘中孔盖油/塞孔、贴边结构件、割地/回流地孔）；
  3. `pcb_routing_guard.py render-svg --input board.json --out board_preview.svg` 离线视觉复核 + `drc_check.py` **严格 0 错误**（确认规则未放宽且 `Netlist/Connection Error = 0`）；
  4. **制造导出与嘉立创 DFM 权威复检（L2 制板）**：
     - **Windows 有嘉立创 DFM 客户端时（主流程）**：由指定执行者运行 `jlc_dfm_check.py run --from-eda --out-dir <工程目录/dfm-check> --json-out <工程目录/dfm-check/dfm_summary.json>` 一键导出 Gerber、跑全量 PCB DFM 并导出解析 `dfm.zip`（线路/阻焊/丝印/钻孔制造几何一律以嘉立创 DFM 为准，不再与 `gerber_guard.py` 近似几何反推冲突；仅用 `gerber_guard.py <zip> --structure-only` 校验包结构完整性）。
     - **无 DFM 客户端环境（降级保底）**：运行 `export_gerber.py` + `gerber_guard.py <zip> --process process.json`。
     - 配合 `export_bom_cpl.py` + `bom_cpl_guard.py check` 均退出码 `0` → `workflow.py confirm` 原话确认 G1–G5 → `release.py --apply` 本地封存（永不下单、永不上传）。
- **不过怎么退**：任一维 `BLOCK` → 回退对应 P2/P3 修复后**重新导出全新制造包并重新确认**（旧确认自动 `STALE` 失效）。

### Phase 6｜首版 Bring-Up 与四要素 ECO 闭环（L1）

- **先干什么**：冷态逐轨测阻查短 → 限流分级上电 → 测空载/带载静态电流、纹波、温升与关键波形回溯 `hw_calc.py` → 需改版时按四要素 ECO（原因/现象/改动项/验证法）同步回写原理图/PCB/BOM 与丝印版本号（见 `bringup-and-eco.md`）。

---

## 3. G1–G5 门禁交接速查与状态机

| 门禁 | 节点 | 必交机读产物 / 硬验收依据 |
|---|---|---|
| **G1 原理图** | S3 | 独立三参 ERC=0 + `schematic_aesthetics_guard.py` 0 BLOCK + 按需 `placement-rules.json` / `power-widths.json` |
| **G2 库/封装** | S4 | 全板 MPN/封装/引脚/EPAD 锁定 + 关联 PCB `Netlist Error = 0`（`SC-06`/`SC-11`） |
| **G3 布局** | P2 | `rules_check.py --live` 0 BLOCK + `mech_baseline.json` + `check-overlaps`/`check-placement` 0 BLOCK（`PC-08`） |
| **G4 PCB** | P4 | `snapshot-board` + `audit-all` 0 BLOCK + `render-svg` 预览 + `drc_check.py` 0 错 + 人工审 WARN |
| **G5 导出放行** | M2 | `jlc_dfm_check.py`（有客户端主流程）或 `gerber_guard.py`（无客户端降级）+ `bom_cpl_guard.py` 0 BLOCK → `release.py --apply` 本地封存 |

- **门禁状态机（`workflow.py`，dialogue 模式）**：`confirm` 须带用户原话 `--user-reply`（拒占位符与代填）；通过(1)须 `--bind` 工程目录内相对路径文件并记 sha256；前序未 `CONFIRMED` 不得确认后序；被绑定文件任一改动或通过后再写 2/3，该门禁及后续全部门禁自动失效（`STALE`/`PENDING`）。`release.py` 封存前当场重跑复核并校验哈希未变、报告剥离绝对路径。
