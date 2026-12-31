# ai-jlceda

> **通用电子硬件工程 + 嘉立创EDA专业版（LCEDA / EasyEDA Pro）全流程** skill —— 覆盖方案计算、原理图全领域评审、内置 CLI/Source API 驱动、生产级 PCB 叠层/布局/布线与后布线语义审计、Gerber / BOM / 坐标独立复核与本地封存，以及首版 Bring-Up / ECO 闭环。
> A universal hardware-engineering & JLCEDA / EasyEDA Pro skill built on a 4-layer fail-closed architecture with zero external dependencies.

状态：**0.86 beta（个人维护分支，通用硬件全流程单一版）** · 许可：MIT（第三方引文见 [LICENSE](LICENSE)） · 常规离线使用 **Python ≥ 3.8 标准库**，铜面重建可选 Shapely 2

> **维护说明**：本 skill 为个人独立维护的唯一通用硬件 skill，不跟随任何上游。连 EDA **只走嘉立创EDA专业版官方内置 CLI**（`lceda-pro` / `easyeda-pro` ≥ 4.1.70），彻底不使用任何 Node.js / 扩展 / 网关 / Bridge 服务。所有版本变更见 [CHANGELOG](CHANGELOG.md)。

---

[原理图模块和供电工况](references/schematic-modules.md)支持参数核算、模块接线、引脚与时序复核。[手册与布局电气复核](references/electrical-review.md)支持脚网、实际路径、静区和参考铜检查。可选的 PDF 转文字工具需要 pypdf，已有文字输入只需标准库。[整板盘点与局部重排](references/board-planning.md)支持识别串件、规划顺序和在批准范围内自动试放。[模块试放与参考铜复核](references/module-routing.md)支持多件联动、预留通道和重铺后逐网量测。[局部布局与双通道样板](references/layout-practice.md)支持在获准姿态中逐网试排、比较和回放。PCB 新增[焊盘出口与器件下方禁走区](references/electrical-routing.md)。画图与布线先读[实操步骤和候选比较](references/design-practice.md)。原理图可用 `route-connections --expected` 写前核对本批引脚。PCB 可用 `scripts/route_trials.py` 对同级普通双端网离线试排，逐网复核方案代价。

离线任务见[执行步骤](references/offline-steps.md)。模型自测见[离线实操](references/deterministic-assist.md#5-离线实操)。用同题检查选网、接线、试排、取舍和漏检，再换题复验。

## 四层工程架构

1. **路由与安全边界层**（[SKILL.md](SKILL.md)）：Step 0 输入分诊 + **L0/L1/L2 三档任务分级** + 高风险安全域强制人工升级 + 5 条按需切入/首尾闭环的主链路 + EDA 写操作 5 步事务 + 十条硬红线。
2. **确定性计算与守卫引擎层**（`scripts/` + `data/`，纯 Python 标准库、零裸阈值）：
   - `hw_calc.py`：IPC-2221 线宽与往返压降（IR Drop）、密脚扇出几何、标准正交+45° 焊盘直出走线顶点生成（`route-path`）、I2C 上拉区间、LDO 结温（联动小板 1.5× 热阻预警）与压差、分压、Buck/Boost 电感与防限流/防饱和 $I_{sat}$、RC、ESD 倒灌与断电域顶起、TVS 钳位链与低温漂、晶振 $C_L$ 与起振负阻裕量、过孔按钻径载流（支持 `external`/`internal` 热模型）、瞬态储能电容压降、IPC-2221B 电气间隙；
   - `chip_guard.py`：10 维芯片特性卡核验（L2/敏感板按需可选）、Pin-to-Pin 替代料差异拦截与一键导出 `placement-rules.json`（支持 `--allow-empty`）；
   - `sch_builder.py`：原理图确定性排版与零断线引擎（回读真实 BBox 与引脚端点/朝向 `read-pins`、声明式零重叠模块装箱 `plan-layout`、按 Pin ID 正交避障自动连线/转标签/挂规范电源地旗 `route-connections`、Golden Netlist 预期网表门禁 `verify-netlist`、整簇同步平移 `move-cluster`）；
   - `pcb_placer.py` + `pcb_router.py` + `repair_advisor.py`：PCB 确定性求解与报错自愈三件套（Best-of-N 零重叠与 `near`/`apart`/HPWL 约束布局求解、密脚同步阶梯扇出、搜索空间原生禁锐角/直角的双层/多层八方向障碍物 A* 寻路与 `--ripup` 最小冲突重排、以及将守卫/DRC/网表报错翻译为可执行 Option A/B 修复菜单）；
   - `schematic_aesthetics_guard.py`：零配置原理图美观性与模块分区隔离守卫（`getState_*` 优先 + 模块框互重叠/窄通道/切器件/缺失检出 + 元器件标识 `0°` 统一朝向与零遮挡检出 + 空页/无 BBox Fail-Closed + `--baseline` 增量零新增退 `0`）；
   - `pcb_routing_guard.py` + `pcb_teardrop.py`：一次全板统一快照（`snapshot-board`，含器件合并焊盘全包络与 Layer 11 圆/矩板框）、**零配置全板器件防重叠与板框越界硬守卫（`check-overlaps`，PC-08）**、**P4 一键七维综合守卫（`audit-all`）**、离线分层 SVG 预览（`render-svg`）、机械孔白名单前后对账、块级距离约束联动防重叠、稳定性与效率全维布线守卫（支持 `--exempt-nets` / `--allow-right-angle` / `--only-nets` / `--baseline`）、差分对防误配审计、电源最小线宽语义审计、PCB 丝印位号统一 `0°` 朝向/≥6mil 线宽/防遮挡与连接器引脚标注守卫（`check-silkscreen`）及官方参数圆弧焊盘泪滴自动生成；
   - `rules_check.py`（支持 `--live` 一键直读当前 PCB 规则、`--json-out` 落盘并输出《P3 布线硬约束速查卡》含最严铜间距/过孔/差分等长/铺铜模式）/ `cli_client.py`（永久静态拦截下单与 `autoRouting`/`startAutoRouting` 自动布线红线 PC-09）/ `drc_check.py`（`--baseline` 零新增退 `0`）/ `jlc_dfm_check.py`（嘉立创 DFM 客户端一键自动运行、Win32 自动切英文输入态防中文 IME 截获快捷键、空壳自愈重试、`inspect` 全量 EDA 坐标定位与盘中孔/孔到线/同网狭缝避障诊断、`--waivers` 留痕豁免）/ `export_gerber.py` / `gerber_guard.py` / `export_bom_cpl.py` / `bom_cpl_guard.py` / `workflow.py` / `release.py`（规范漂移检测工具位于 `tools/spec_drift.py`）。
3. **按需领域知识库层**（`references/`，单篇 `< 20KB`、单层无嵌套）：资深硬件工程师双轨六阶段 SOP（先干什么→怎么干→怎么验）、七大领域原理图评审（假设先行）、通用生产级 PCB 叠层/热/EMC/DFM、内置 CLI 与 4.1.128 黄金 JS 范例、高风险升级与 Bring-Up/ECO、**嘉立创 DFM 官方使用说明与一键自动化指南（`jlc-dfm.md`）+ PCB 四大分析模块（`jlc-dfm-pcb-rules.md`）+ SMT 元件装配分析模块（`jlc-dfm-smt-rules.md`）**、嘉立创工艺与 BOM/坐标规范。
4. **缺陷注入自测与治理层**（`tests/` + `tools/`）：682 项主回归（含原理图避障、异网净距和候选试排）+ 38 项 Agent Skills 规范校验 + 隐私扫描 + 自动生成的 [`docs/workflow.html`](docs/workflow.html)。

---

## 核心闭环与能力边界

| 阶段 | 能做（可复现 / 确定性） | 明确边界（绝不越界宣称） |
|---|---|---|
| **方案与算账** | `hw_calc.py` 算线宽、热耗、分压、电感、RC、ESD 倒灌、TVS 钳位链、晶振 $C_L$ 与并联过孔 | 工程公式估算，不替代 3D 电磁场/热流场仿真与实机测试 |
| **原理图评审（G1/G2）** | 五问工况 + 兄弟板比对 + 七大领域量化评审 + 三参原生 ERC + 产出可机读 `placement-rules.json` / `power-widths.json` | 缺原厂手册或仅扫描 PDF 标待确认；ERC 通过 ≠ 电路功能正确；无法离线验证 C 编号与实物对应 |
| **PCB 布局布线（G3/G4）** | `rules_check`（P1 先定尺子）+ 机械孔白名单前后断言 + 块级距离校验 + 短线正交/45°短切角/零锐角/零直角 + 电源最小线宽审计 + 原生严格 DRC | 不替代真实 3D 装配或全局自动布线求解；未实现鼠线/可布线性评分一律记 `NOT_MEASURED` |
| **制造导出与封存（G5）** | `gerber_guard` 反推板框/线宽/孔径/槽宽/阻焊桥/板边/孔环/丝印；`bom_cpl_guard` 规范化与交叉校验；`workflow`/`release` 哈希留痕封存 | 线距/焊盘距/丝印字高由原生 DRC 负责；不判断贴片极性/旋转；**永不下单、永不上传** |
| **Bring-Up 与高风险升级** | 冷态测阻 → 限流上电 → ECO 四要素回写规范；高压/市电、锂电 BMS、安全关键系统、RF/EMC 认证强制标红人工签审 | 不操控物理仪器，绝不自主宣称通过安规/EMC 认证 |

---

## 依赖与兼容

| 项 | 要求 |
|---|---|
| Python | ≥ 3.8，**仅标准库**（零 `pip install`） |
| 离线能力 | `hw_calc`、`chip_guard`、`schematic_aesthetics_guard`（离线模式）、`rules_check`、`pcb_routing_guard`（离线模式）、`gerber_guard`、`bom_cpl_guard`、`spec_check`、`workflow`、`release`（维护工具：`tools/spec_drift.py`） |
| 连 EDA 能力 | `cli_client`、`schematic_aesthetics_guard`（在线模式）、`pcb_routing_guard`（在线模式）、`pcb_teardrop`、`drc_check`、`export_gerber`、`export_bom_cpl` —— **只走官方内置 CLI**（客户端 ≥ 4.1.70） |
| 已验证环境 | 嘉立创EDA 专业版 4.1.126 / 4.1.128 / 4.1.140（内置 CLI 探活、Source API、原理图美观守卫、PCB 机械孔/布局/布线/泪滴与严格 DRC 均实测通过）；Gerber 解析在 3.2.149、4.1.93 与 4.1.140 导出上验证 |
| 工艺口径 | 国内站 jlc.com（数值抓取于 2026-10-30）；出厂前跑 `tools/spec_drift.py` 并人工抽查 |

---

## 安装与自检

将本目录（根部直接包含 `SKILL.md`、`scripts/`、`data/`、`references/`、`assets/`）放入或软链到您的 AI 工具 Skills 目录，然后执行自检：

```bash
python -B tools/validate_skill.py .
python -B tools/privacy_scan.py .
python -B scripts/spec_check.py --validate-data
python -B tests/run_tests.py
```

**安装后三项自检**：
1. `SKILL.md` 的 `metadata.version` 为 **`0.65`**；
2. `scripts/cli_client.py`、`scripts/hw_calc.py`、`scripts/chip_guard.py`、`scripts/pcb_routing_guard.py` **存在**；
3. `scripts/bridge_client.py` **不存在**（本 skill 彻底不使用网关/Bridge）。

---

## 快速开始

```bash
S="/absolute/path/to/ai-jlceda"
# 1) 确定性电路/载流/热耗计算（无需 EDA）
python $S/scripts/hw_calc.py trace-width --current 2.0 --temp-rise 10 --copper-oz 1
python $S/scripts/hw_calc.py tvs-chain --vin-max 15 --vrwm 15.5 --vbr-min 16.7 --vc-max 24.4 --ic-abs-max 28

# 2) 初始化工程与查看白名单任务
python $S/scripts/workflow.py init ./myboard --apply
python $S/scripts/workflow.py plan --task list

# 3) PCB 规则预检 + 机械孔保护 + 布局/布线语义审计
python $S/scripts/rules_check.py --preset "JLCPCB Capability(Two Layers Board)" --process ./myboard/process.json
python $S/scripts/pcb_routing_guard.py snapshot --out ./myboard/mech_baseline.json
python $S/scripts/pcb_routing_guard.py check-placement --rules ./myboard/placement-rules.json
python $S/scripts/pcb_routing_guard.py verify-holes --baseline ./myboard/mech_baseline.json
python $S/scripts/pcb_routing_guard.py check-routing --json-out ./myboard/routing.json
python $S/scripts/pcb_routing_guard.py check-power-widths --rules ./myboard/power-widths.json

# 4) 制造文件复核与本地封存（不上传、不下单）
python $S/scripts/gerber_guard.py board_gerber.zip --process ./myboard/process.json
python $S/scripts/bom_cpl_guard.py check --bom bom.csv --cpl cpl.csv --gerber board_gerber.zip
python $S/scripts/release.py ./myboard --version V1.0 --gerber board_gerber.zip --bom bom.csv --cpl cpl.csv
```

---

## 统一退出码与维护纪律

- **全脚本统一退出码**：`0` = 声明范围内无硬阻断（允许 WARN）；`1` = 检出硬违例（BLOCK）；`2` = 缺声明/缺证据/输入非法/CLI 异常（BLOCKED / NEEDS_EVIDENCE）。
- 新增或修改任何工艺/物理阈值只改 `data/*.json`（禁止脚本内裸阈值，由测试 B07 守护）；更新 `data/known-pitfalls.json` 或测试数后运行 `python -B tools/gen_flow_doc.py docs/workflow.html` 同步文档；升版本号必须同步 `SKILL.md`、`CHANGELOG.md`、`README.md`。
- 全流程图表见 [`docs/workflow.html`](docs/workflow.html)；踩坑登记簿见 [`data/known-pitfalls.json`](data/known-pitfalls.json)。

**Not affiliated** with JLCPCB / 嘉立创 / EasyEDA. Short quotations in `data/*.json` remain the property of their sources.
