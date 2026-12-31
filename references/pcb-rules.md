# P1–P4 PCB 规则与评审

## 目录

1. [嘉立创官方预设规则（T0 来源）](#1-嘉立创官方预设规则t0-来源已实测读取)
2. [预设 = 建议值，工艺页 = 极限值](#2-预设--建议值工艺页--极限值)
3. [P1 规则流程](#3-p1-规则流程)
4. [画 PCB 时的嘉立创 DFM 前置设计红线（Design-by-DFM）](#4-画-pcb-时的嘉立创-dfm-前置设计红线design-by-dfm)
5. [与 P2–P4 的接口（板框/槽孔与规则衔接）](#5-与-p2p4-的接口板框槽孔与规则衔接)
6. [PCB 丝印位号与连接器引脚标注规范](#6-pcb-丝印位号与连接器引脚标注规范check-silkscreen)
7. [边界](#7-边界)

---

## 1. 嘉立创官方预设规则（T0 来源，已实测读取）

你的客户端内置 6 套嘉立创官方预设，可由 API 直接读取（`eda.pcb_Drc.getAllRuleConfigurations(true)`，原始快照 `data/rule-presets/_all_raw.json`）：

| 层别 | 预设名 |
|---|---|
| 单层 | `JLCPCB Capability(Single Layer Board)` |
| 双层 | `JLCPCB Capability(Two Layers Board)` |
| 多层 | `JLCPCB Capability(Multiple Layers Board)` |
| 另有 | High Frequency / Aluminum Substrate / Copper Substrate |

离线自测可直接用内置预设跑门禁（无需连 EDA）：`python scripts/rules_check.py --preset "JLCPCB Capability(Two Layers Board)" --process process.json`；已有当前规则 JSON 时用 `--config rules.json`。

每套含四块：`Spacing`（安全间距矩阵、其他间距）/ `Expansion`（阻焊/锡膏扩展）/ `Physics`（线宽、过孔、差分、网络长度）/ `Plane`（铺铜与内电层）。安全间距是下三角矩阵，行列为 `Track / SMD Pad / TH Pad / … / Via / Copper Zone / Board Outline / Hole`。

## 2. 预设 = 建议值，工艺页 = 极限值

| 项目 | 官方预设（recommended） | 工艺页（limit） |
|---|---|---|
| 1oz 最小线宽：单层 / 双层 / 多层 | 0.102 / **0.127** / 0.102 mm | 0.10 / 0.10 / 0.0889 mm |
| 2oz 最小线宽 | 0.203 mm（三套） | 双层 0.16 / 多层 0.15 mm |
| 1oz 安全间距（线-线） | 0.102 mm（三套） | 同线宽极限 |
| 过孔内径最小：单 / 双 / 多 | 0.3 / 0.3 / **0.2** mm | 0.3 / 0.15 / 0.15 mm |
| 过孔外径最小：单 / 双 / 多 | 0.5 / 0.5 / **0.3** mm | 0.5 / 0.25 / 0.25 mm |
| 孔边到孔边 | 0.3 mm | 0.2 mm |
| 阻焊扩展（焊盘单边） | 0.051 mm | ≥0 |

> **本表数值来自 `data/*.json`（`data/jlc-pcb-capabilities.json` 与 `data/rule-presets/_all_raw.json`），人读表不得手改**；改动规范必须改 `data/*.json`（带来源、抓取日期、原文片段）后重跑 `scripts/spec_check.py --validate-data`。此表仅供人读速查，可能滞后于数据文件。

因此：**规则不要低于预设**；确需低于预设的，必须有工艺依据与留痕，且不得低于 limit。三档判定即由此而来（见 spec-provenance）。

## 3. P1 规则流程

1. 按层数选对应预设作基线（不要凭记忆填数）。
2. 在其基础上建网络类（电源/高速/普通），线宽 ≥ 预设最小值；差分对按阻抗计算结果设置（阻抗需官方计算器 + 板厂确认，目标阻抗数字不等于线宽）。
3. 写回：`eda.pcb_Drc.overwriteCurrentRuleConfiguration(ruleConfiguration)`；网络类 `createNetClass(name, nets, color)`、差分 `createDifferentialPair(...)`。
4. 保存规则配置快照作为证据；规则被放宽会让 DRC 一并放宽，**所以 DRC 通过不等于满足工艺**。
5. **规则门禁（在线一步到位 / 离线均支持）**：
   ```bash
   # 推荐：在线一键直读当前 PCB 规则、落盘留证并输出《P3 布线硬约束速查卡》
   python $S/scripts/rules_check.py --live --process process.json --save-config rules.json --json-out constraints.json

   # 离线 / 调试：先 dump JS 再 exec 后复核
   python $S/scripts/rules_check.py --dump-js > rules.js
   python $S/scripts/cli_client.py exec rules.js --out rules.json
   python $S/scripts/rules_check.py --config rules.json --process process.json --json-out constraints.json
   ```
   它把规则里的线宽/线距/焊盘距/板边/过孔/孔距/阻焊扩展下限当作"实测值"，按三档对照嘉立创工艺：低于极限→BLOCK，介于极限与建议→WARN；同时自动回读原生差分对等长容差、自定义网络类与爬电规则，并打印/落盘《P3 布线硬约束速查卡》（最严铜间距/最小线宽/过孔规格/差分对列表）。官方三套预设自测全 PASS——**前提是声明的 `layers` 与 `copper_oz` 与该预设的层别一致**。注意这检查的是**规则值**，不是设计实际值；设计实际是否违规由 EDA 原生 DRC 负责。

## 4. 画 PCB 时的嘉立创 DFM 前置设计红线（Design-by-DFM）

画板（布局、布线、打孔、阻焊、丝印、开槽）阶段直接按以下嘉立创 DFM 规则前置约束，避免导出 Gerber 进 DFM 才返工（数值为 DFM 客户端默认规则参考，硬工艺极限仍以 `data/*.json` 与板厂为准）：

| 维度 | 设计阶段必须守住的目标值 | 对应 DFM 检测项与危险线 |
|---|---|---|
| **线宽** | 普通信号 ≥ `5 mil`（推荐 `≥ 6–8 mil`），不贴着 `4 mil` 极限画 | `lines`（危险 `< 4 mil`） |
| **铜间距** | 异网/同网线距、线距铜皮、焊盘距焊盘、盘到线 ≥ `6 mil`；**严禁 `0.00 mm` 焊盘叠压与同网 `< 4 mil` 极窄锐隙** | `line2line` / `line2line_same` / `pad2pad` / `pad2line`（危险 `< 4 mil`） |
| **PTH 插件孔到线** | **所有走线距金属化插件孔边缘 ≥ `9 mil`（推荐 `≥ 12 mil`）** | `pth2line`（危险 `< 7 mil`，极易踩红） |
| **VIA 过孔到焊盘** | **过孔外缘距贴片焊盘 ≥ `6 mil`（危险 `< 4 mil`）**；**2/4 层常规板严禁在 0402/0603/细脚等普通贴片焊盘上直接打盘中孔**（必须短线扇出 `10–15 mil` 后再打孔，仅大面积 EPAD 散热盘允许打散热过孔阵） | `via2pad` / `hole_on_pad`（防回流吸锡立碑、虚焊与细脚打穿） |
| **铜到板边** | 走线/焊盘外缘距普通锣边 ≥ `8–10 mil`；**V-CUT 边必须 ≥ `0.4 mm`（`16 mil`）** | `line2edge` / `pad2edge` |
| **阻焊桥与露线** | 相邻阻焊开窗桥宽 ≥ `6 mil`（危险 `< 4 mil`）；异网走线距阻焊开窗 ≥ `6 mil`（危险 `< 3 mil`）；避免用碎线/多边形拼阻焊开窗 | `bridge` / `coverage` / `fills` |
| **钻孔与槽孔** | PTH 孔边距 ≥ `8–10 mil`；**严禁短槽（槽长必须 ≥ `2 × 槽宽`）**；槽宽留足裕量；**清理所有单面无连接孤立过孔与裸线头** | `pth_2_pth` / `short_slot` / `slot_width` / `via_stub` / `line_stub` |
| **丝印与装配** | 丝印线宽 ≥ `6 mil`、距焊盘/钻孔 ≥ `7–10 mil`；波峰焊混装板插件焊盘距贴片焊盘预留 `≥ 120 mil`（`~3 mm`） | `ssl_w` / `ss2pad` / `ss2pth` / `tht2smd` |

## 5. 与 P2–P4 的接口（板框/槽孔与规则衔接）

- 布局分区、机械孔白名单、45° 走线守卫、电源线宽审计与铺铜重载收尾详见布局布线规范；本节仅补充与板厂规则直接绑定的硬接口：
- `autoLayout` 调用前须先 `typeof` 判断；**永久严禁调用 `autoRouting` / `startAutoRouting`**（`PC-09` / `BR-04`，`cli_client.py` 发送前硬红线拦截），PCB 全部走线须按《P3 布线硬约束速查卡》逐网手动规划布线。
- 评审（G4/G5）须先跑 `pcb_routing_guard.py audit-all --with-jlc-dfm`（跳过与 DFM 冲突的离线丝印几何检查）与 `drc_check.py` 清零 `Connection Error`，再用 `jlc_dfm_check.py` 跑嘉立创 DFM 客户端权威复检（无客户端环境降级跑 `gerber_guard.py`）。
- 板框用 11 层 Polyline；槽孔用挖槽区域；有铜槽最小宽 双面 0.5 / 多层 0.35mm，无铜槽 1.0mm，且**槽长必须 ≥ `2 × 槽宽`**（防短槽断钻咀）。

> **上条数值来自 `data/*.json`（`data/jlc-pcb-capabilities.json`），人读表不得手改**；改动规范必须改数据文件后重跑 `scripts/spec_check.py --validate-data`。

## 6. PCB 丝印位号与连接器引脚标注规范（`check-silkscreen`）

- **位号朝向统一**：所有可见元器件丝印位号（`pcb_PrimitiveAttribute` / `Designator`）统一采用 `0°` 水平正向（自左向右读），禁止横竖混排或倒置；优先置于器件外侧空白板面，避免压在 IC/接插件本体下导致焊接后不可读。
- **零遮挡与工艺线宽**：位号与所有丝印文字（`pcb_PrimitiveString`）严禁压盖焊盘/过孔开窗（防阻焊开窗削字或焊锡污染），严禁位号与位号或位号与丝印文字互压；丝印线宽统一 `≥ 6 mil`（`0.15 mm`，满足嘉立创制板清晰度下限），字高建议 `26–40 mil`（紧凑板引脚标注不低于 `24 mil`）。
- **连接器引脚功能丝印清晰对齐（严禁“孤儿编号图例”）**：所有对外总线、电源、烧录调试（SWD/UART）、射频天线及传感器连接器（`CN*` / `H*` / `J*` / `E*`）须在顶层丝印（Layer 3）清晰标注各针脚功能，并遵循“**首选逐针对齐直标，次选逐针印号+图例**”原则：
  1. 空间允许时，直接将信号名（如 `VIN / 485B / 485A / GND`）与对应焊盘的 Y/X 坐标 1-to-1 对齐排布，看针即读功能，无需多余编号；
  2. 紧凑排针空间不足而改用编号图例（如 `1:GND 2:RST / 3:SWD 4:SWC / 5:3V3`）时，**必须在连接器封装外侧与每一颗焊盘精确对齐印出清晰可见的逐针编号（`1 2 3 4 5`）**，严禁只在旁边写 `1:xxx 2:yyy` 却在排针处看不到对应数字（仅标单个 `1` 也不够直观）；
  3. 所有引脚定义必须回溯原理图或原厂芯片手册实测核对（如 PY32F002B 为 `PB6=SWD / PA2=SWC`，严禁凭其他 MCU 惯性盲标）。
- **自动化守卫与目视闭环**：`snapshot-board --out board.json` 一次拉取后，离线执行 `pcb_routing_guard.py check-silkscreen --input board.json`（拦截非 `0°` 位号、`<6 mil` 细丝印、过小字高、丝印压焊盘/互压、连接器零引脚丝印及编号图例缺逐针编号 `LEGEND_PIN_NUM_MISSING`），并结合离线 SVG/PNG 整板目视复核与原生 `drc_check.py` 清零。

## 7. 边界

线距、焊盘距、连通性与网表错误由 EDA 自身 DRC（`drc_check.py`）负责；**制造几何项（线宽/间距/焊盘距/孔环/PTH孔到线/VIA到焊盘/阻焊桥/开窗露线/丝印距焊盘与孔/槽宽/无连接过孔）在 Windows 有嘉立创 DFM 客户端时由 `jlc_dfm_check.py` 权威实测**，无客户端环境由 `gerber_guard` 离线反推；机械孔完整性、同层器件全包络零重叠与板框越界（`check-overlaps`）、块级距离、短线正交/45° 短切角/零锐角/零直角、差分对与电源最小线宽由 `pcb_routing_guard`（`audit-all --with-jlc-dfm`）校验；IPC-2221 载流线宽与基础热耗裕量由 `hw_calc.py` 确定性估算。精确受控阻抗求解、3D 电磁场/SI/EMC 与热流场仿真仍需板厂阻抗计算器、专业仿真工具与实测，不得在报告中宣称“已仿真认证”。
