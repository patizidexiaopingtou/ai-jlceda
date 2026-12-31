# Changelog

格式参考 Keep a Changelog；版本号遵循语义化版本。0.x 表示功能完整但尚未经过足够多真实工程与触发实测。

## [0.86] — 2026-12-31

- 0.82 至 0.86 以一套测试版发布。新增虚拟整板布局、端头向外直出、器件本体禁穿、两层多点网冲突重排及独立几何审计。
- 保留固定接口，优先比较关键网，输出双面 SVG 和功能脚标签连接图。未通过的方案不输出合格文件名。
- 真实板按芯片功能脚、手册定位和外围拓扑生成复核草案，缺项目预算和独立意图不自动确认。

## [0.81] — 2026-12-30

- 0.75 至 0.81 的七项工作合并为一次测试版。新增四题独立执行及核分、检查点恢复、缺证和无解回归。
- 按目标生成步骤，按脚本、规则、输入、前序报告复用结果。运行只写任务包内的复核目录。
- 在普通网移动窗口中按截面需求追加试排顺序，淘汰不合规解，按 45 分可测指标比较，另列 55 分未核项。用端点图复查选中几何。
- 铜面分支可选 Shapely 2，按两层实际正片、钻孔和锚点重建铜组，检查对层缺口及混网。
- 按问题检索九条带证据级别的案例。增加局部引脚对齐、几何触点复验和 SVG 对照图。未授权任何自动写板。

## [0.74] — 2026-12-30

- 新增反馈、分压、I²C 上拉、RC、去耦、跨域串阻六类模块。按真实脚序展开独立网表，核容差、上下电和异常工况。
- 分别检查原理图、PCB 和独立意图，区分缺脚、空脚、错料和共同错误。原始同步快照按画布唯一匹配。
- 三端网增加方向和障碍约束下的直接 T 形，合并前去掉重复边。模块局部接线按实际线段反查全部触点。

## [0.73] — 2026-12-30

- 提取原厂文本的页行、引脚表、数值和指导语气，区分候选、独立设计意图与项目预算。可选 PDF 入口使用 pypdf。
- 按功能脚发现同步降压、去耦和晶振外围件，复核网络、双臂路径、静区和同版参考铜。缺少实际路径时保留待核项。
- 板级规划可按专项材料重算保护网和禁走区。新增合成练习、原厂资料归纳示例和负向测试。

## [0.72] — 2026-12-30

- 盘点整板网络，按两脚串件识别普通网络链，隔离已有铜、未知和专项网。跨串件继续追踪专项信号。
- 在移动窗口内生成候选，按余量试线。只撤回本轮冲突候选，保留无关线和孔，合并后重新核验。全部失败则不输出候选。
- 修正多器件跨面校验误用最后一个器件层号的问题。增加两套离线规划实操和回归测试。

## [0.71] — 2026-12-30

- 多器件分组、公共轴正交旋转、姿态组合试走和指定截面剩余空间检查。单件输入和回放沿用原格式。
- 增加同版本对层参考铜多边形复核，量测直线中心线覆盖率、累计缺口及坐标。需要上游提供已核实的连通铜区。
- 补充多器件与独立铜复核合成练习及回归用例。所有新操作仅离线执行。

## [0.70] — 2026-12-30

- 两层板单件离线试放，联动旋转端头，先核障碍再逐网试排，保留超预算和碰撞原因。任何候选都不写板。
- 补充保护网提示、供电返回引脚配对、干扰源与敏感线投影筛查。无铜回流结论。
- 淘汰项自动留在项目本地回放，新增可复现实操题、原理图双通道样板和三条匿名经验。主回归增加 29 项。

## [0.69] — 2026-12-30

- 为已有输入的离线接线、普通网试排和报告诊断增加简短执行步骤。
- 输出候选对首个有效方案的逐网有符号差量，显示告警类型、相同几何和未测项，保留完整原始证据。

## [0.68] — 2026-12-30

- 修正修复助手漏读整板 reports 和多页 issues 的问题，增加汇总校验、首项处理、复验提示、未检查项和覆盖缺口。
- 新增本地合成实操，可换题、重算并分别核对原理图、布线取舍、问题定位与漏检。

## [0.67] — 2026-12-30

- 增加普通贴片端头出线、器件本体与分层禁走区检查，接入寻路、扇出、试排和回读守卫。普通外框与已核实的禁区分开处理。
- 补充晶振、功率电感、采样、天线、隔离及高速通道的布局约束和返工示例。

## [0.66] — 2026-12-30

- 增加从电路意图、样板排版、回流与瓶颈到候选比较和返工的实操步骤。
- 原理图支持写前对照本批独立网表、避开已知旧线与引脚，阻断无路可走的标签及无效预期。
- PCB 增加离线双端网试排和逐网比较，修正缺端点假通过、出线折返与粗栅格异网穿越。结果仍需原生回读、实铜与电气复核。

## [0.65] — 2026-12-30

- 增加分工、工程状态、增量检查计划、DFM 自动派工与回执校验、经验检索六个模块，保留原有 make/work 分步方式。
- 两端保留各自既有 EDA 和 DFM 适配。增量计划仅供迭代，最终交付全检。

## [0.64.1] — 2026-12-30

- 增加 dfm_handoff.py，自动生成最小任务单并核验输入与输出。
- 明确指定副模型独占 DFM 执行、重试与汇总，主模型负责复杂设计和验收。修正默认降级与用户分工冲突。
- 补充封装开窗重开复验、多板网表绑定、Gerber 光圈归一和原始报告追溯。

## [0.63] — 2026-12-29

- 主副协同增加版本交接、过期证据作废和独立复核要求，区分在线画布、持久化工程与已投产版本。
- 新增只读 readback_guard.py，比对单文档三份快照。增加删除残留、焦点变化、乱码、未知提交结果和孤立地网的处置说明与离线回归。

## [0.62] — 2026-12-29

- **主入口 `SKILL.md` 瘦身、原子路由细化与主副模型强弱协同机制（`SKILL.md` + `references/model-collaboration.md` + `references/commands-cheatsheet.md` + `references/jlc-dfm.md` + `scripts/sch_builder.py` + `data/design-rules.json` + `README.md` + `plugin.json`）**：
  - 主 `SKILL.md` 渐进式披露重构与多模型冷启动复测精修：将原 9 行宽扇出入口表（单行最多挂 7 篇文档）拆细为 16 行原子任务映射（单步聚焦先读 1–2 篇、跨域按依赖链渐进补齐，全部 29 篇 reference 一层可达，并明确 `universal-workflow.md` 覆盖 `L0/L1/L2` 与 `Phase 0–6`）；将 40+ 条全量 CLI 命令与 `assets/*.template.json` 索引下沉至 `references/commands-cheatsheet.md`，主文件保留高频离线计算冒烟入口（兼容 `AU13`）与跨阶段全局红线；
  - 统一“任何情况下永不自动下单、永不对外上传设计数据”的绝对口径（消除原主文件“未经授权不下单”与 `capabilities.md` 的语义冲突），拒绝越界请求时附带合规替代路径；
  - 防能力封顶松绑：将“禁止手算坐标”精准收窄为禁止未经回读或求解的凭空手猜，明确授权主模型在超出内置脚本边界时（异形铜皮、等长绕线、复杂寄生参数建模等）基于真实快照自主编写离线 Python 几何/物理求解脚本并经守卫核验落盘；`repair_advisor.py` 改为批量/跨层报错优先用，非敏感区铺铜与敏感区克制挖空表述去绝对化；`jlc-dfm.md` 允许盘中孔局部夹死需微调相邻网时发起一次定向授权；
  - 新增 `references/model-collaboration.md` 与 `SKILL.md`「执行模式（单模型 / 主副协同）」小节：L0 静默单模型，L1/L2 在需确认工艺/范围时合并轻问、无需反问时自主静默调度，解耦“同模型上下文隔离子代理”与“异构轻量模型”降级逻辑，固化全流程强弱分工矩阵与 4 条硬护栏；
  - 修正 `commands-cheatsheet.md` 中 `sch_net_groups.py` 入参（改传 `sch_snapshot.py` 原理图网表而非 PCB `board.json`），补全 `sch_snapshot.py`/`spec_check.py`/`--overwrite`/`python -B`/PowerShell `$S` 写法、`--manifest` 输出方向与 `dfm-result/dfm.zip` 路径；
  - 修复 `scripts/sch_builder.py` `_flag_box_ok` 裸浮点字面量（收归 `data/design-rules.json` `netflag_half_width_units`/`netflag_height_units`），`B07` 与全量回归测试达成 100% 通过，并同步 `plugin.json` 与 `README.md` 版本声明至 `0.62`。

## [0.61] — 2026-12-29

- **嘉立创 DFM 高危红项清零实战沉淀（`scripts/jlc_dfm_check.py` + `data/known-pitfalls.json` + `references/jlc-dfm.md` + `references/cli-runtime.md`）**：
  - 升级 `jlc_dfm_check.py`：
    1. `_layer_name_to_num` 补充顶/底层阻焊与丝印层映射（`.gts`/`.gbs`/`.gto`/`.gbo` 及 `topsolder`/`bottomsolder`/`topsilk`/`bottomsilk` → 1/2），解决 `bridge`/`coverage` 展开时 `layer_num=None` 无法同层反查焊盘与走线的问题；
    2. 新增 `_diagnose_solder_bridge`（自动定位两侧最近同层焊盘，区分 `DIFF_NET_BRIDGE_HIGH_RISK` 异网 `<3.5mil` 连锡高危、`FINE_PITCH_SOLDER_BRIDGE` 密脚封装与 `INTER_PAD_SOLDER_BRIDGE`，并内置 `-3937` 锡膏哨兵值避坑提示）与 `_diagnose_solder_coverage`（自动分型 `SAME_NET_COVERAGE_FP` 同网出线误报与 `DIFF_NET_EXPOSED_TRACK` 异网真露线高危）；
    3. `hole_on_pad`/`via2pad` 移孔顾问新增第 3 阶段微移/缩环解救（`stage=3`：`4mil` 起小步滑移 + 缩环至 `12/20mil`，强制外铜环距同网焊盘 `≥4.5mil` 防反生 `pad2pad` 红项，同时保证 `via2pad ≥8.5mil`）；
  - 新增 4 条实测踩坑记录至 `data/known-pitfalls.json` 并同步进 `references/jlc-dfm.md` 与 `references/cli-runtime.md`：`PC-22`（阻焊扩展 `-3937` 哨兵值静默失效与多轮截断复检）、`PC-23`（`4.0mil` 线宽双门限提宽与 DRC `×10` 坐标回调）、`PC-24`（移孔 `Fill Region` 擦碰 / `pad2pad` 反生 / 贴盘脱焊防线）及 `BR-08`（系统盘满载致 `pcb_Drc.check` 静默返回 `undefined` 与重启页签激活自愈）；
  - 新增回归用例 `V66J` 覆盖阻焊层号映射、`bridge`/`coverage` 自动诊断及 `stage=3` 微移缩环解救。

## [0.60] — 2026-12-29

- **嘉立创 DFM 实战闭环与弱模型精准诊断升级（`scripts/jlc_dfm_check.py` + `scripts/repair_advisor.py` + `references/jlc-dfm.md` + `references/pcb-rules.md`）**：
  - 新增 `jlc_dfm_check.py inspect` 全量明细展开与自动诊断子命令（支持 `--category`、`--severity`、`--board-json`、无效类别提示），经真实大板 12 批弱模型（`deepseek-v4.1-flash`）实测迭代沉淀五大诊断引擎：
    1. `line_stub` 自动分型：`OVERHANG_STUB_TRIM`（精确旋转矩形距离 `_seg_rot_rect_dist` 识别中段穿越焊盘、斜线边沿擦角虚搭焊盘 `pad_corner_graze`、过孔及中段搭接同网支线端点，严禁弱模型误删断网；`_count_endpoint_connections` 同步改用旋转矩形避免短边探出残桩漏判）、`TRUE_DEAD_END_STUB`、`ISOLATED_STUB`、`CONNECTED_OR_PAD_EXIT` 与 `RF_OR_TEST_SUSPECT`；
    2. `line2line_same` 覆铜 8mil(`r8`) 描边假阳性自动识别（`POUR_OUTLINE_FP`），全样本为误报时 `parse` 自动降级为 `FILTERED_FP`；
    3. 2/4 层常规板 `hole_on_pad` / `via2pad` 自动分型（`EPAD_THERMAL_VIA` ≥ 80×60mil 或 ≥ 50×50mil 且位于器件中心被 ≥ 8 颗小引脚围绕的小封装 QFN 散热盘合法豁免、`FINE_PITCH_PAD_PIERCED` 细脚打穿极高危、`NORMAL_SMD_VIA_IN_PAD` 普通小贴片立碑/虚焊高危）与两阶段纯标准库避障移孔顾问（一阶段 45mil 原外径、二阶段 85mil 远距/对 `hole<=12mil` 试 `20mil` 缩环；精确旋转矩形距离 `_pt_rot_rect_dist` + **同层拓扑无跨异网线墙** `_seg_seg_dist` 校验，直接给出 `【就近可移】`/`【远距可移】`/`【远距/缩环可移】` 推荐坐标或 `【局部夹死】`）；
    4. `pth2line` / `npth2line` 锁定孔关联与径向外推方向诊断（区分 `HOLE_TO_LINE_PUSH_CLEAR` 与 `HOLE_TO_LINE_PUSH_WITH_NEIGHBOR` 并点名外推侧近邻障碍）；
    5. `pad2pad` 同网焊盘↔过孔狭缝识别（`SAME_NET_PAD_TO_VIA_SLIVER`）与 `min_move_mil=4` 小步外挪避障推荐。
  - 加固 Windows 桌面端自动化鲁棒性：内置 Win32 `EnsureEnglishIme`（`WM_IME_CONTROL(IMC_SETOPENSTATUS=0)` + `WM_INPUTLANGCHANGEREQUEST(00000409)` 强制关闭中文 IME 切英文半角）、UIA 优先直接点击 `文件(F)` 菜单项 + 焦点重置重试、以及空壳 `dfm.zip` Fail-Closed 拦截与导入就绪自愈重试；
  - 沉淀合法工程豁免清单（`--waivers`）与弱模型防过度分析/防跨线死磕守则，补全 `V66A`–`V66I` 单元测试（全量 460 项）。
- **原理图确定性排版、真实引脚连线与 Golden Netlist 对账引擎（`scripts/sch_builder.py`）**：
  - 新增零依赖脚本 `sch_builder.py`，提供 `read-pins`（一次回读真实 BBox 与引脚端点坐标/朝外方向）、`plan-layout`（按模块声明意图确定性零重叠装箱并生成分色虚线框）、`route-connections`（按 Pin ID 沿引脚外延自动正交避障连线、长距自动转 0° 标签、规范挂载朝上电源旗与朝下 `Ground` 地旗）、`verify-netlist`（预期网表 vs 实际网表集合门禁，精准拦截断线悬空、漏连分裂、串网短接与多余支路）及 `move-cluster`（整簇同步平移防拉断线）。
- **PCB 确定性约束布局、密脚扇出与八方向避障寻路引擎（`scripts/pcb_placer.py` + `scripts/pcb_router.py`）**：
  - 新增 `pcb_placer.py`，基于 `snapshot-board` 的 `board.json` 与 `placement-rules.json`，在锁定机械孔、固定件与板框的前提下通过 Best-of-N 候选求解零重叠、满足 `near`/`apart` 距离约束并优化鼠线 HPWL 的布局方案；
  - 新增 `pcb_router.py`，支持密脚同步成束阶梯扇出（`fanout`，外侧拐点延后 $e = p(\sqrt{2}-1)$）与双层/多层八方向（0°/45°/90°）障碍物 A* 寻路（`route`，搜索空间原生禁止锐角与 90° L 形直角、双层板底层保护地平面、支持 `--ripup` 最小冲突重排，严格遵守 PC-09/PC-10/BR-03 手工图元先孔后线分批写回）。
- **轻量模型报错翻译顾问与确定性闭环工作流（`scripts/repair_advisor.py` + `references/deterministic-assist.md` + `SKILL.md`）**：
  - 新增 `repair_advisor.py`，自动汇总 `verify-netlist`、原生 DRC、`pcb_routing_guard` 与 `schematic_aesthetics_guard` 报告并输出带 Option A/B 命令的结构化修复菜单；
  - 新增 `references/deterministic-assist.md` 固化逻辑与几何解耦的 5 步原理图/PCB 闭环 SOP，并补充 V64/V65 系列单元测试回归。

## [0.59] — 2026-12-28

- **嘉立创 DFM 客户端一键自动化与智能降噪解析（`scripts/jlc_dfm_check.py`）**：
  - 新增零依赖脚本 `jlc_dfm_check.py`，支持 `run --from-eda` / `run --gerber` 一键完成 Windows 嘉立创 DFM 客户端导入 Gerber、执行 PCB 全量分析、`Alt+F → E → D` 导出 `dfm.zip` 并解析 `dfm.json`；支持 `parse` 跨平台离线解析；
  - 内置官方高频误报降噪：结合 `Drill_PTH_Through_Via.DRL` 自动过滤过孔误判为插件孔的 `pth_ar` 假红项，区分高危制造红项与待核误报项（`tht2smd` / `coverage`），并支持 `--board-json` 将 DFM 坐标反查至最近 EDA 器件位号与网络。
- **官方 DFM 知识库入库与复检去冲突（`references/jlc-dfm*.md` + `scripts/pcb_routing_guard.py` + `SKILL.md` + `README.md`）**：
  - 新增 `references/jlc-dfm.md`（操作与一键指南）、`references/jlc-dfm-pcb-rules.md`（PCB 四大模块全量检测项与官方误报边界）、`references/jlc-dfm-smt-rules.md`（SMT 18 项检测细则与 BOM 匹配流程）并更新知识库导航名录；
  - 为 `pcb_routing_guard.py audit-all` 新增 `--with-jlc-dfm` 开关，跳过与嘉立创 DFM 冲突的离线丝印几何检查；明确有 DFM 客户端时制造几何项以 DFM 为唯一权威，`gerber_guard.py` 仅用 `--structure-only` 做包完整性快检。
- **DFM 规则左移至 PCB 设计阶段（`references/pcb-rules.md` + `references/pcb-placement.md` + `references/routing-priorities.md`）**：
  - 将 DFM 核心门槛（线宽 ≥ 5 mil、铜距/焊盘距 ≥ 6 mil、PTH 插件孔到线 ≥ 9 mil、VIA 到焊盘 ≥ 6 mil、V-CUT 边 ≥ 0.4 mm、禁短槽槽长 ≥ 2×槽宽、清无连接废孔 `via_stub` 与裸线头 `line_stub`）反向固化进布局、布线与规则文档。

## [0.58] — 2026-12-28

- 提炼继电器多页接线、镜像与旋转定位、通道映射、极性和触点检查。明确原生 ERC、脚本自验和导入回读各自的证据范围。
- 新增 sch_net_groups.py，按独立声明检查同网、异网、指定网络和额外分支。扩展 sch_wire_guard.py 的零长度、端点分量和未拆段 T 结复核，补充六个回归用例。

## [0.57] — 2026-12-28

- 新增单页导线结构检查和四个回归用例。检查删除记录、缺组、空组、端点相接却分组及重复网络属性。

- 增加内置模块改用外接 USB 的支路清理、共享供电和生产文件核查。
- 补充多板离线会话、删除记录、切板回读、原理图加载后复查与通道编号差异的排查方法。

## [0.56] — 2026-12-27

- 双层差分增加离线单链筛查，拒绝支路、交叠、断段、孤环及无对应端点的过孔。
- 补充固定层数、两种主地覆盖口径、地网分裂诊断、中文回读和多轮交付核对。
- 增加 V61 离线回归及逐版比较要求。

## [0.55] — 2026-12-26

- 增加离线直线和普通过孔对照，允许同一直线反向和等效分段，报告多出、缺失、叠放、线宽及层别差异。
- 增加接口保护支路、固定铜、磁件禁铺区、局部改线恢复和出图复核流程。
- 补充 V60 系列离线回归。

## [0.54] — 2026-12-26

- 新增单页源码记录和跨类型 ID 查重，兼容活动页末记录不带分隔符。
- 版面守卫支持按 UUID 显式声明纯说明页，核实页签、图框、文本包络和采集完整性。多页基线按页对账，报告保留总量及增量。
- 加入只读 PCB 复查的活动版本定位、制造层连通性、屏蔽引脚与装配差集核验方法。

## [0.53] — 2026-12-26

- **大板制造核查 100× 级算法提速（`scripts/bom_cpl_guard.py` + `scripts/gerber_guard.py`）**：
  - `bom_cpl_guard.board_from_gerber()` 改为仅解析板框层（`outline`）提取尺寸与坐标范围，避免为取板框重复触发全板阻焊桥/丝印/孔环计算（447 器件大板耗时由 ~150s 降至 <0.05s）；
  - `gerber_guard.py` 对 `_check_mask_bridge`（按 X 排序精确 Sweep-line 剪枝）、`_check_silk_to_pad`（预计算外接框 + `bisect` 二分滑窗 + 重叠下界早停）与 `_check_annular`（空间桶哈希匹配同心焊盘 + 孔距 Sweep-line）完成纯标准库无损加速，数学结果 100% 等价。
- **高危擦边焊盘自动检出与器件重叠清晰分层（`data/design-rules.json` + `scripts/pcb_routing_guard.py`）**：
  - 新增 `PCB.ROUTE.PAD_GRAZING`（配置化规则 `check_pad_grazing` / `pad_grazing_severity` / `pad_grazing_min_depth_mil`，零裸阈值）：精确检出走线中心线落在同网 SMD 焊盘边缘之外、仅靠半线宽擦边搭接且无其他主线进盘的虚连高危项（自动排除铺铜层及已有主线进盘的焊盘）；
  - `check_component_overlaps` 新增 `body_envelope_overlap_count` 并将致命焊盘直接叠压（`pad_overlap=True`）置顶优先排序，命令行摘要明确区分致命焊盘叠压、本体丝印包络重叠与板边出框。
- **多代理增量复检防误判规范与回归测试（`references/verification-ledger.md` + `tests/run_tests.py`）**：
  - 在 `references/verification-ledger.md` 新增多代理/外部模型复检交叉核验纪律（缺陷清单仅作候选线索，动图/删线前须基于实时 `board.json` 与网表复核，拦截器件误认与必要短桥线误删）；
  - 新增回归测试 **`V58A`–`V58D`**（411 → **415** 项全绿）并同步重生成 `docs/workflow.html`。

## [0.52] — 2026-12-25

- **制造守卫与布线守卫三项实战加固（`scripts/gerber_parse.py` + `scripts/bom_cpl_guard.py` + `scripts/pcb_routing_guard.py`）**：
  - **`gerber_parse.py` 支持 `Oval` aperture 宏**：新增 `_p_oval` 注册至 `SHAPE_PARSERS["Oval"]`，精确解析 EasyEDA Pro v4.1+ 旋转椭圆焊盘宏（`%AMOval*1,1,$1,$2,$3*1,1,$1,$4,$5*20,1,$1,$2,$3,$4,$5,0*%`），消除 `GB.APERTURE.UNKNOWN: ['Oval']` 假告警并将旋转椭圆焊盘真实纳入阻焊桥、丝印与铜到板边几何核查；
  - **`bom_cpl_guard.py` 支持 DNP 裸焊盘同步清洗与 `--json-out`**：`normalize` 新增显式 `--filter-cpl-by-bom`（按已验 BOM 位号集过滤 EDA 导出 CPL 中残留的 `addIntoBom=false` / `NC(DNP)` 裸焊盘行并打印 `dropped_not_in_bom` 清册）；`check` 新增 `--json-out` / `--overwrite` 落盘，并在 `X.BOM_CPL.SET` 阻断消息中自动识别疑似 `NC/DNP` 差集并给出清洗命令指引（不放松硬门禁）；
  - **`pcb_routing_guard.py` 消除焊盘铜皮内端点假残桩误报**：`check_routing_angles` 中 `PCB.ROUTE.DANGLING_STUB` 补齐真实旋转焊盘铜皮包络判据 `_is_inside_pad_copper()`，大焊盘及跨封装外扩焊盘内部的合法走线端点不再误报为开路天线残桩，盘外悬空残线仍严格拦截 `BLOCK`。
- **实测避坑与参考文档完善（`data/known-pitfalls.json` + `references/cli-runtime.md` + `references/gerber-export.md` + `references/bom-cpl.md` + `tests/run_tests.py`）**：
  - 新增 **`SC-24`**（同符号跨封装换料禁用保留旧封装的 `replace`，须走 `SC-22` `remove+add` 还原 `Unique ID` 并回读 `getState_Footprint().name` 验真；合法 `NC` 绑带/预留件规范设 `NC(DNP)` + `addIntoBom=false` 并配合 `--filter-cpl-by-bom` 清洗 CPL）；
  - 新增 **`PC-21`**（跨封装焊盘外扩的 ±150~200 mil 空间裁剪离线全障碍精算、同网钻孔防 `VIA_IN_SMD_PAD` 盘中孔、接驳竖段截短防残桩、共线顶/底层过孔沿原 45° 线滑移及中心线入盘深度防擦边焊盘）；
  - 新增 **`BR-07`**（二进制 ZIP 备份严禁 `file.text()` 须走 `arrayBuffer()`+Base64+`zipfile.testzip()`；大板复合同步拆分多段 `exec` 防 180s 超时，超时后禁盲目重放写脚本须先只读探针回读状态）；
  - 新增回归测试 **`V57A`–`V57D`** 并同步重生成 `docs/workflow.html`。

## [0.51] — 2026-12-25

- **多页原理图免切页离线审计、批量 BOM 归一化保 PCB 映射、空脚 NC 落盘与三段同步策略（`data/known-pitfalls.json` + `references/cli-runtime.md` + `references/api-map.md` + `references/library-selection.md` + `tests/run_tests.py`）**：
  - 新增 **`SC-21`**：大工程多页原理图批量审计（悬空 `_NETLABEL_`/`NETFLAG` 与全板 BOM 核算）显式切至目标主原理图已知页面 UUID 并核验 `docInfo` 防多板 `getAllSchematicPagesInfo()[0]` 串板，使用 `sys_FileManager.getSchematicFile()` 一次性导出全页 `.epru` 与 `DEVICE` 源码包离线解析（规避逐页切签超时与 `getProjectFile()` 超 8MB 失败）；
  - 新增 **`SC-22`**：批量原理图同参数/跨封装换料走 `Source remove(withWires:false)+add` 后，按页 `openDocument` + `waitForAllDocsConsistent` + 画布 `sch_PrimitiveComponent.modify(newId, { uniqueId: oldUid })` 100% 还原 `Unique ID` 保 PCB 映射不断，短补线走画布 `sch_PrimitiveWire.create` 自动吸附防 `SC-03`（补充 `SCH_SourcePin.getGeometry` 参数名 `primitiveId` 及实例覆写属性触发 `ATTRMATCHCODE` 说明）；
  - 新增 **`SC-23`**：原理图空引脚批量打 NC 标记不使用不落盘的画布 `setState_NoConnected`，须取画布真实 `pinId` 后调用 `eda.sch_SourcePin.setNoConnect` 持久化；
  - 新增 **`PC-20`**：已有 2 层板叠加器件标准化与 BOM 归一化时先离线将新焊盘叠加 `board.json` 仿真防定制 BGA 新增 NC 球撞死顶层走线，严格按「0 改焊盘批次 → 器件标准化单项 → 跨封装批次」三段独立同步 PCB，段尾 `save` + 严格 DRC 0 错误 + `snapshot-board` 收口，跨封装冲突区回读实测新焊盘尺寸与底层空带精算让位；
  - 在 `references/api-map.md` 增补 `getSchematicFile` / `setNoConnect` 速查与黄金代码范例，在 `references/library-selection.md` 增补三段式 BOM 归一化规范，新增回归测试 **`V56A`**（406 → **407** 项全绿）并同步重生成 `docs/workflow.html`。

## [0.50] — 2026-12-24

- **板边连接器跨封装统一替换、多接口插拔间距统筹与布线衔接闭环（`data/known-pitfalls.json` + `references/cli-runtime.md` + `references/routing-priorities.md` + `tests/run_tests.py`）**：
  - 新增 **`PC-19`**：沉淀原理图跨封装同款替换（优先复用工程库已验证器件、按引脚偏移与 `mirror/rotation` 算准锚点原位 `remove(withWires:false)+add`、回读引脚坐标与三参 ERC 零悬空后再同步进 PCB）、板边多接口公头包络与面板筋条间距统筹（齐平板边伸出量、通孔顶底层自然分面进线去冗余过孔）、写前目标文档 UUID 自动激活护栏、同层真实点-线段净距预检以及 `drc_check` + `check-routing --only-nets`（拦截主干衔接点 45° 锐角）+ `verify-frozen` 四重验收闭环；
  - 新增回归测试 **`V55A`**（405 → **406** 项全绿）。

## [0.49] — 2026-12-24

- **禁铺区第一性原理独立裁决与两轮跳板缝合地孔闭环（`SKILL.md` + `references/power-rf-audit.md` + `references/cli-runtime.md` + `data/known-pitfalls.json`）**：
  - 新增 **`PC-18`**：明确审查禁铺区不得盲从旧工程“已锁定”块，必须按实际电压/IPC-2221 间隙、PPTC 主散热路径（端头铜箔主导）、绝缘木桶原理（整网最短爬电距离）及天线形态（外接 IPEX 屏蔽模组与 50Ω 馈线须满铺参考地，仅板载辐射体全层禁铺）逐块独立判断；修正 `power-rf-audit.md` 中“保险丝本体”一刀切表述为“AC/高压一次侧熔断器”；
  - 固化同批对外 1.5kV+ 隔离变压器双层 `MULTI` 对称中带禁铺（先清中带误打无走线纯缝合 `GND` 过孔，保护过高速线背靠背磁件对层参考地）+ 2kV 跨接阻容体下与网口金属屏蔽孔双层净空；
  - 固化基于真实制造层（支持 `LPD/LPC` 与 `G36/G37`）的**两轮跳板缝合地孔**（首轮填单面空洞、次轮借新铺对层地铜填双层孤岛）与逐颗双面有效落铜实测验真（0 单面废孔）。

## [0.48] — 2026-12-24

- **接口屏蔽地局域包络与非隔离接口解绑规范（`references/power-rf-audit.md`）**：明确同外形带金属屏蔽壳的隔离接口（如以太网）与非隔离接口（如 RS485/传感）分置不同板边时，避免跨板拉长线强联外壳形成耦合天线；按隔离与机壳 PE 边界在原理图解绑非隔离外壳（就近多点接 `GND` 或独立局部 RC），将机壳地/屏蔽地收拢在隔离网口前后屏蔽穿孔构成低感抗局域闭环，并就近迁移共模汇总电容与单点跨接 RC（保留双外壳 BOM 兼容），同时为网口非隔离直流回流脚留出对层宽主地通道。
- **平台实测避坑（`data/known-pitfalls.json` + `references/cli-runtime.md`）**：新增 **`SC-20`**（`sch_SourcePrimitiveComponent` 无 `getAll()` 且 `updateAttribute` 不改网名，切网旗走原位 `removeNetFlag + addNetFlag` 零 `$1N` 漂移；PCB 搬移旋转器件后布线前须回读焊盘真实坐标；核准 `pcb_PrimitiveVia.create` 孔径在前、外径在后）与 **`PC-17`**（焊盘改回 `GND` 或器件迁出后须同步清理原位失效 `PROHIBIT COPPER` 禁铺区防重铺反锁断连）。
- **快照与禁铺检测加固（`scripts/pcb_routing_guard.py` + `tests/run_tests.py`）**：修复 `LIVE_BOARD_SNAPSHOT_JS` 两处 `pcb_PrimitivePour.getState_ComplexPolygon()` 未经 `getSource()` 解包直接返回对象的序列化隐患；新增全量 `prohibit_regions` 采集（兼容原 `regions` 仅含 `NO_FILLS=6` 不破坏泪滴脚本）及 `find_gnd_pads_in_prohibit_regions()` 离线校验；补充回归测试 **V53A–V53B**（402 → **404** 项全绿）。

## [0.47] — 2026-12-23

- 补充跨版本实测范围、供电支路与共用保护、射频匹配与天线选项、磁件及带电插座核对。新增改线后并联针脚与回流检查。

## [0.46] — 2026-12-23

- 按任务入口、约束层次和验证范围重组主文档。补充布局布线顺序、过孔选点、差分与等时、图框分页与模块化审图。
- 新增带符号的时延窗口计算和编号差分候选识别。默认参数用于筛查，设计约束以实际接口和工艺为准。

## [0.45] — 2026-12-23

- 新增 compare_schematic_revisions，按位号对比引脚、网络、封装和 BOM 字段。补充电源符号继承与拼板设置持久化复核。

- 补充多板改版、画布与工程源码差异、旧铜检查及飞线分页。工作方法可自选，单独判断制造放行。
- 快照附带焊盘编号、孔形、金属化和铺铜外框。同步检查独立报告原生 ERC 错误，同位号多板无法消歧时不再猜测。

## [0.44] — 2026-12-22（高速老线硬锁定与低速受控微调分级守卫 `verify-frozen --allow-low-speed-adjust` + 通用防坑 SC-19/PC-14..PC-16）

### 通用硬件改版与射频/结构防坑升级

- **`scripts/pcb_routing_guard.py` + `data/design-rules.json`**：
  - 在 `data/design-rules.json` 新增通用高速网名特征库 `pcb.routing.high_speed_net_patterns`（覆盖时钟/晶振、DDR/SDRAM、USB/HDMI/MIPI/SATA/LVDS/PCIE、以太网 RMII/RGMII/MDIO/TX/RX、SDIO/eMMC/SPI/I2S/RF，零裸阈值）；
  - 升级 `verify_frozen_board()` 与 CLI 子命令 `verify-frozen` 新增 **`--allow-low-speed-adjust`**：当旧板改版授权“高速老线绝对不动、普通低速老线可局部微调”时，命中高速特征的老线/老孔任何修改仍强制 `BLOCK`（`PCB.FROZEN.HIGH_SPEED_MODIFIED`），其余普通低速老线微调归入 `WARN`（`PCB.FROZEN.LOW_SPEED_ADJUSTED`）并列明清册。
- **`data/known-pitfalls.json` + `SKILL.md` + `references/pcb-placement.md`**：
  - 新增 **`SC-19`**（无板载天线的半孔无线/RF 模组严禁将 RF 馈点脚悬空 NC，须配齐匹配网络与 IPEX/SMA 天线座或明确焊盘）；
  - 新增 **`PC-14`**（改版扩框须同步外扩全部板边/排母架空子板外设并保持双排母原精确间距）；
  - 新增 **`PC-15`**（旧板删件后须主动清理通往已删焊盘的悬空死端残线 Dead-end Stubs）；
  - 新增 **`PC-16`**（`pitch ≤ 0.5 mm` 密脚 IC 同步成束平行阶梯扇出 + 异形大通孔 `max(w, hole)` 与无网 `holes[]` 避障铁律 + 高速硬锁/低速受控微调策略）。
- **`tests/run_tests.py`**：新增 **V49A–V49C**（385 → **388** 项全绿），验证 `verify-frozen --allow-low-speed-adjust` 对高速老线硬阻断与低速微调降级放行、CLI 退出码及 `SC-19 / PC-14..PC-16` 知识库一致性。

## [0.43] — 2026-12-22（旧板增量改版冻结区守卫 `verify-frozen` + `sch_pcb_sync_guard --baseline-erc` 历史 NC 差分 + PowerShell UTF-8 BOM 兼容 + SC-18/PC-12/PC-13）

### 复杂旧板增量改版核心守卫（轨道 B 保留已验证核心布线不动）

- **`scripts/pcb_routing_guard.py`**：新增 `verify_frozen_board()` 与 CLI 子命令 **`verify-frozen`**（支持 `--baseline`、`--current`、`--mutable-nets`、`--mutable-comps`、`--pos-tol-mil`、`--json-out`），在旧板改版后逐一断言未涉及改动网络的既有器件坐标/所在层、既定铜走线（兼容同网同层共线自动合并）与既定过孔 100% 完好未遭误删或误移（检出 `PCB.FROZEN.COMP_DELETED` / `PCB.FROZEN.COMP_MOVED` / `PCB.FROZEN.LINE_MODIFIED` / `PCB.FROZEN.VIA_DELETED` 直接 `BLOCK`）。
- **`scripts/sch_pcb_sync_guard.py`**：新增 **`--baseline-erc`** 参数支持轨道 B 旧板改版 ERC 差分——旧板原理图原本遗留的合法 NC 悬空脚自动降级为 `WARN(SYNC.SCH_HISTORICAL_FLOATING_ERC)` 不再误阻断为 `DO_NOT_IMPORT_TO_PCB`，任何新增脱焊悬空脚仍强制 `BLOCK`。
- **`scripts/spec_check.py` + `scripts/sch_pcb_sync_guard.py`**：JSON 读取统一改为 `utf-8-sig`，彻底兼容 Windows PowerShell `Out-File -Encoding utf8` 产生的 UTF-8 BOM 文件，避免 `rules_check.py` 等脚本解析时报 `Unexpected UTF-8 BOM`。

### 447 器件复杂大板实测避坑与文档/测试同步

- **`data/known-pitfalls.json` + `SKILL.md` + `references/cli-runtime.md` + `references/pcb-placement.md`**：新增 **`SC-18`**（画布 `sch_PrimitiveWire.create` 拒斜线/共线重叠/<10mil 短段；改 `addIntoBom`/`otherProperty` 须走组件实例 `toAsync()+done()` 避开 `cmdKey` 解构异常）、**`PC-12`**（旧板增量改版须做 Frozen-Copper-Aware 避冻结 Top 走线布局、清理搬家网络须删 `Line+Via+Fill(旧泪滴)+Arc` 四件套、并用 `verify-frozen` 验收）、**`PC-13`**（`board.json` 离线预检/避障布线须读 `line['w']`/`via['dia']` 并纳入全板 `Fill/Region/Arc/Polyline` 实心铜块障碍）。
- **`tests/run_tests.py`**：新增 **V48A–V48E**，覆盖 `verify-frozen` 全绿/共线合并兼容/误移器件/误删冻线/误删冻孔阻断、`sch_pcb_sync_guard --baseline-erc` 历史 NC 降级与新增悬空拦截、`spec_check.load_json` UTF-8 BOM 兼容以及 `SC-18 / PC-12 / PC-13` 知识库一致性。

## [0.42] — 2026-12-18（资深硬件工程师实战流重构 + 器件全包络防重叠 `check-overlaps` + 永久禁自动布线红线 + P1 尺子速查卡 + 七维一键守卫 `audit-all` + PC-08..11）

### 资深硬件工程师作业流重构（先干什么 → 怎么干 → 怎么验 → 不过怎么退）

- **`references/universal-workflow.md`（R2）+ `SKILL.md`（R2）**：在保留 L0/L1/L2 三档分级与增量复核的基础上，建立**双轨接手分诊**（轨道 A 从零新板 / 轨道 B 接手已有旧板先无损体检锁结构基准再逐层止血，严禁跳步），并将全流程按 Phase 0–6 明确每阶段“先干什么 / 怎么干 / 怎么验 / 不过怎么退”，把离线预验算、先孔后线、密板孤立 SMD GND 主动就近打地孔与多维交叉验收固化为硬流程。

### 新增确定性硬守卫、工具与红线（零裸阈值）

- **`scripts/pcb_routing_guard.py` + `data/design-rules.json`**：
  - 在 `data/design-rules.json` 新增 `pcb.forbid_auto_routing: true` 与 `pcb.placement` 全数据化阈值；
  - 升级 `LIVE_COMPONENTS_JS` 与 `LIVE_BOARD_SNAPSHOT_JS`，合并器件本体与全部焊盘 `getPrimitivesBBox` 全包络（含 `pad_bbox`）并采集 Layer 11 圆形/矩形板框；
  - 新增 `check_component_overlaps()` 与零配置子命令 **`check-overlaps`**（同步内嵌进 `check-placement`，`--rules` 改为可选），硬拦截同层器件全包络/焊盘重叠（`PCB.PLACE.COMPONENT_OVERLAP`）与器件出板框（`PCB.PLACE.OUT_OF_BOARD`），告警过紧净距与近板边（PC-08）；
  - 新增 **`audit_pcb_all()`** 与 **`audit-all`** 一键七维综合守卫（复用 `snapshot-board` 或单次拉取同时联动 `verify-holes` + `check-overlaps` + `check-placement` + `check-routing` + `check-diff-pairs` + `check-power-widths` + `check-silkscreen`）。
- **`scripts/cli_client.py`**：新增 `AUTO_ROUTING_CALLS` 静态红线拦截，发送前永久阻断 `autoRouting` / `startAutoRouting`（PC-09），强制所有 PCB 全手动分区布线。
- **`scripts/rules_check.py`**：新增 `extract_routing_constraints()`、`render_routing_constraints()` 与 `--json-out`（共用 `--overwrite` 防覆盖）；`DUMP_JS` 同步附采 `getAllDifferentialPairs()` 并兼容 `config`/`cfg`；P1 阶段直接输出 **《P3 布线硬约束速查卡》**（最严铜间距如 `SMD Pad ↔ Track`、过孔上下限、差分对最大等长容差与板卡已定义差分对列表、铺铜热焊盘连接模式）。

### 实测避坑、规范清理与回归测试

- **`data/known-pitfalls.json` + `references/pcb-placement.md` + `references/cli-runtime.md` + `tools/gen_flow_doc.py`**：同步 `SC-06` 与 `BR-04`；新增 **`PC-08`**（原生 DRC 不检器件全包络重叠）、**`PC-09`**（严禁自动布线）、**`PC-10`**（4.1.128 先建线后建孔导致跨层连通图未缝合，须先孔后线）与 **`PC-11`**（4.1.128 DRC `Connection Error` 按 MST 飞线双端点报出 + 密板孤立 SMD GND 焊盘须主动就近打地孔直下底层地平面）；清理过时孤儿文档 `docs/release-verification.md` 并重生成 `docs/workflow.html`。
- **`tests/run_tests.py` & `.github/workflows/verify.yml`**：新增 **V46A–V46I**（9 项，365 → **374** 项全绿），覆盖器件全包络/焊盘重叠与圆板/矩板越界硬拦截、`check-overlaps`/`check-placement` CLI 联动、`cli_client.guard` 永久拦截 `autoRouting`/`startAutoRouting`、`rules_check` 速查卡与 `--json-out` 防覆盖、七维 `audit-all` 全绿与单维阻断、及 `PC-08..PC-11` / `BR-04` 一致性；同步修复 `W26`/`RL19` 在 Windows 短路径/管理员环境下的跨平台测试稳定性，以及 CI 中两处已淘汰旧单测引用（替换为 `spec_check.py --validate-data`）。

## [0.41] — 2026-12-16（PCB 丝印位号 0° 统一朝向与连接器引脚功能标注规范 + check-silkscreen 自动守卫）

- **PCB 丝印规范与黄金 JS 范例（`SKILL.md` + `references/pcb-rules.md` + `references/api-map.md`）**：
  - 固化 PCB 丝印设计红线：可见元器件位号统一 `0°` 水平正向且置于器件外侧空白区、线宽统一 `≥ 6 mil`（`0.15 mm`）字高 `≥ 24 mil`、严禁压焊盘/过孔开窗或互压遮挡；对外/总线/电源/SWD/天线/传感器连接器（`CN*`/`H*`/`J*`/`E*`）遵循“首选逐针对齐直标，次选逐针外侧印齐编号（`1 2 3 4 5`）+ 图例，严禁孤儿编号图例”，并按原理图/原厂手册实测核对引脚定义（如 PY32F002B `PB6=SWD / PA2=SWC`）。
  - 在 `references/api-map.md` 补充 `3b` 节 PCB 位号 `pcb_PrimitiveAttribute.modify` 与连接器引脚丝印 `pcb_PrimitiveString.create` 黄金 JS 范例。
- **PCB 丝印自动守卫（`scripts/pcb_routing_guard.py` + `data/design-rules.json`）**：
  - `snapshot-board` 一次全板快照新增采集 `silk_attrs`（自动按非零 BBox 过滤隐藏位号）与 `silk_strings`（顶/底层丝印文字）；`data/design-rules.json` 新增 `pcb.silkscreen` 参数组（零裸阈值）。
  - 新增 `check-silkscreen` 子命令，检出 `PCB.SILK.DESIGNATOR_ORIENTATION`、`PCB.SILK.LINE_WIDTH_THIN`、`PCB.SILK.FONT_TOO_SMALL`、`PCB.SILK.OVERLAP_TEXT`、`PCB.SILK.OVERLAP_PAD`、`PCB.SILK.CONNECTOR_UNLABELED` 与 `PCB.SILK.LEGEND_PIN_NUM_MISSING` 7 项丝印质量告警。
- **回归测试（`tests/run_tests.py`）**：新增 **V44A**（359 → **360** 项）并同步重生成 `docs/workflow.html`。

## [0.40] — 2026-12-16（原理图按电路类型分区隔离规范 + 模块框自动守卫 + SC-10/SC-11 整块搬移与 PCB 泪滴网名同步避坑）

- **原理图分类型隔离与分色虚线框规范（`SKILL.md` + `references/schematic-layout.md` + `references/api-map.md`）**：
  - 固化原理图必须按电路功能类型分区并在图面物理隔开（电源输入/DC-DC 红色系、二级 LDO 橙色、MCU 主控含专属去耦/复位紫色、RS485/总线深蓝、外部/SWD 接口青绿、传感器/RF 墨绿与琥珀、设计备注石板灰），明确 A4/A3 框间留白通道、框内留白与双行标题样式。
  - 固化已有原理图整块安全搬移 4 步 SOP（物理连通簇整数栅格位移 + 两阶段隔离暂存移线 + 四清零验收）与黄金 JS 范例。
- **原理图模块分区自动守卫（`scripts/schematic_aesthetics_guard.py` + `data/design-rules.json`）**：
  - `LIVE_SCH_JS` 新增采集 `sch_PrimitiveRectangle` 模块框；在 `design-rules.json` 新增 `min_frame_dim_units=60`、`min_frame_gap_units=20`、`min_parts_for_frame_warn=12`（零裸阈值）。
  - 新增 4 项分区守卫：`SCH.AESTH.FRAME_OVERLAP`（`BLOCK`，自动放行合法嵌套子框）、`SCH.AESTH.FRAME_CUTS_PART`（`WARN`）、`SCH.AESTH.FRAME_GAP_NARROW`（`WARN`）与 `SCH.AESTH.MISSING_MODULE_FRAMES`（`WARN`）；新增 `comp_attrs`/`net_attrs` 采集与 4 项标识/接口守卫：`SCH.AESTH.ATTR_ORIENTATION`（`WARN`，元器件位号/参数值强制 `0°` 水平正向）、`SCH.AESTH.NETLABEL_ORIENTATION`（`WARN`，网络标签/电源地文字强制 `0°` 水平正向）、`SCH.AESTH.ATTR_OVERLAP`（`WARN`，检出位号/参数值互压、压本体/导线/文本/网络旗与跨模块框边）及 `SCH.AESTH.CONNECTOR_UNLABELED`（`WARN`，对外/调试/传感器连接器缺引脚定义标注）；同步在 `schematic-layout.md`、`schematic-review.md` 与 `api-map.md` 固化接口引脚定义块规范与黄金 JS 范例。
- **平台真值与避坑补全（`data/known-pitfalls.json` + `references/cli-runtime.md`）**：
  - 新增 **`SC-10`**（原地移线自动合线串网、扁平数组斜折/浮点噪声 `modify failed!`、`Name` 属性须 `toAsync` 移位、零长线改外移 10 单位补短线）与 **`SC-11`**（关联 PCB 同步 `$1N` 网名须同步更新 `pcb_PrimitiveFill` 泪滴填充区）；对齐 `SC-01` 优先画布 `modify` 说明；修正 `README.md` 版本自检残留并重新生成 `docs/workflow.html`。
- **回归测试（`tests/run_tests.py`）**：新增 **V43A / V43B / V43C / V43D**（355 → **359** 项）。

## [0.39] — 2026-12-15（模型能力解绑与 L0/L1/L2 分级 + 单次全板快照与离线 SVG 预览 + 增量退出码/Fail-Closed/计算器缺陷修复）

### 释放模型能力与流程分级减负

- **`SKILL.md` + `references/universal-workflow.md` + `references/stage-approvals.md` + `references/schematic-review.md`**：
  - 建立 **L0（局部编辑/单点计算）/ L1（单阶段专项评审或局部改板）/ L2（完整制板与 G1–G5 封存）** 三档任务分级：L0 不触发 `chips.json` / `placement-rules.json` / `power-widths.json` 与 `workflow.py confirm`；`chips.json` 全库统一为 L2/敏感板按需可选（缺手册不硬造）。
  - 五问工况升级为**假设先行 + 显式声明前提（Assumption-First）**，仅高风险安全域或不可逆改图冲突时停手追问，常规审图单轮直接产出实质结论。
  - `SKILL.md` 去重瘦身并统一坑位指向 `cli-runtime.md` / `data/known-pitfalls.json`；精炼红线 #8 允许简单线性分压/RC 列式自算。
  - `assets/placement-rules.template.json` 与 `assets/power-widths.template.json` 增加 `"_example_only": true` 警示，`pcb_routing_guard.py` 硬拦未修改示例模板直接充当项目门禁；`chip_guard.py export-placement` 新增 `--allow-empty`。

### 效率跃升与“画得对”底座

- **`scripts/pcb_routing_guard.py`**：
  - 新增 **`snapshot-board --out board.json`** 一次 CLI 调用采集全板完整几何（孔/器件+BBox/焊盘/走线/过孔/圆弧/铺铜/Fill/NO_FILLS），`verify-holes`、`check-placement`、`check-routing`、`check-diff-pairs`、`check-power-widths` 与 `pcb_teardrop.py` 全部离线复用同一快照（G4 全板拉取 6 次 → 1 次）。
  - 新增纯标准库 **`render-svg --input board.json --out preview.svg`** 离线分层矢量预览，补齐 BR-06 拦截卡死导出后的视觉复核通道。
  - `check-routing` 新增工程权衡豁免 `--exempt-nets`（豁免 RF 天线/异形铜皮的 `NON_45_ANGLE`/`RIGHT_ANGLE`）与 `--allow-right-angle`（明确低速板将 `RIGHT_ANGLE` 降级 `WARN`；锐角 `<80°` 与悬空残线永不豁免）。
- **`scripts/hw_calc.py` + `data/hw-calc-constants.json`**：新增 **`route-path`** 子命令，确定性生成“焊盘边正中正交直出 + 45° 短切角 + 终点轴向进入”走线顶点序列（mm & mil）。
- **`scripts/rules_check.py`**：新增 **`--live`**（可选 `--save-config`），一键直读当前 PCB 规则（免去 `--dump-js` → `cli_client exec` → `--config` 三步）。
- **`references/api-map.md`**：补充 4.1.128 实测《高频写操作黄金 JS 范例》（原理图移件/放地/连线/独立 ERC、PCB 读焊盘/画 45° 走线/解锁删线/安全重建铺铜）。

### 准确性修复与文档-数据同源

- **增量复核语义闭环**：`pcb_routing_guard.py`、`schematic_aesthetics_guard.py`、`drc_check.py` 在 `--baseline` 增量模式下零新增阻断统一返回退出码 `0`（并显式提示 `HISTORICAL_BLOCK/HISTORICAL_DRC`）；`pcb_routing_guard.py --only-nets` 的 `--json-out` 始终写入完整全板报告防连续增量污染基线；`_routing_issue_sig` 去掉易变 `track_id`。
- **Fail-Closed 补齐**：`schematic_aesthetics_guard.py` 与 `pcb_teardrop.py` 统一采用 `getState_*` 优先回退；原理图在线采集空页或 BBox 全缺失按 Fail-Closed 报 `BLOCKED(2)` 并输出 `coverage`；`pcb_teardrop.py` 拒绝全 NaN 静默 0 泪滴并自动跳过已有同网同层焊盘 Fill 防重复叠加。
- **计算器与守卫缺陷修补**：`hw_calc.py` 为 Buck 补齐 `ILIM(max) < I_peak` 限流跌落 `BLOCK`、LDO 联动小板 `1.5x RθJA` 估算超温 `WARN`、`via-current` 新增 `--barrel-model external|internal` 保守选项；`pcb_routing_guard.py` 修复 `check-placement` `metric=bbox_edge` 缺框静默退化问题，排除 `LED/KEY/BAT/PWR` 等非差分前缀误配；`spec_check.py --validate-data` 扩展校验 4 份辅助 `data/*.json`；修齐 `pcb-placement.md` 阈值与条目计数漂移。
- **回归测试**：`tests/run_tests.py` 新增 **V42A–V42H**（347 → **355** 项全绿）。

## [0.38] — 2026-12-15（脚本瘦身提纯 + EPAD 拓扑识别与焊盘直出指导 + 原生差分对/网络类规则回读 + SC-09/PC-07 平台避坑）

### 架构瘦身与入口提纯（给模型减负，保留纯确定性裁判）

- **`scripts/` 从 20 个精简至 16 个**：移除已被零配置 `schematic_aesthetics_guard.py`、`pcb_routing_guard.py` 与原生 ERC/DRC 替代的孤立重型旧三件套（`geometry_audit.py`、`export_schematic_evidence.py`、`schematic_spec_check.py` 及其 `assets/schematic-project.template.json`、`references/geometry-evidence.md`、旧专项单测）；将仅面向维护者的联网脚本 `spec_drift.py` 移至 `tools/spec_drift.py`；同步清理 `SKILL.md`、`workflow.py`、`validate_skill.py`、`gen_flow_doc.py` 与各 `references/*.md`。

### 通用守卫精度升级（零裸阈值）

- **`scripts/pcb_routing_guard.py` + `data/design-rules.json`**：
  - 升级 QFN/DFN 散热焊盘（EPAD）识别为**大尺寸 + 拓扑双轨判定**（新增 `thermal_epad_topo_min_dim_mm=1.1`、`thermal_epad_topo_max_dist_mm=2.5`、`thermal_epad_topo_min_surrounding_pads=4`）：对被四周/对侧外围焊盘包围的紧凑中心散热焊盘（如 3×3mm QFN-16/20/24 1.5–1.8mm EPAD），不再误报普通贴片 `VIA_IN_SMD_PAD` 与 `PAD_CORNER_EXIT`，改为结构化 `epad_via_notes` 工艺提醒（确认盘中孔盖油/塞孔与钢网开窗率 60%–70%）。
  - `PCB.ROUTE.PAD_CORNER_EXIT` 新增 `suggested_axial_exit_mm` 字段与人类可读直出距离提示（基于实测 `pad_half_len + pad_exit_min_clear_margin_mm`，消除大焊盘直出试错）。
- **`scripts/rules_check.py`**：新增 `extract_extra_rule_notes(cfg)`，在 P1 规则核查时同步回读并提示工程原生 **Differential Pair（差分对线宽/间距/等长容差，兼容 4.1.128 字段 `differentailPairLenTolerMax`）**、**自定义网络类线宽规则** 与 **Creepage Distance（爬电距离）**，避免布线完成后才触发隐性原生 DRC 约束。

### 平台真值与 API 避坑补全

- **`data/known-pitfalls.json` + `references/cli-runtime.md` + `references/api-map.md`**：
  - 新增 **`SC-09`**：记录 `SCH_SourcePrimitiveComponent.replace` 跨封装 BBox 差 >5% 触发 `REPLACE_REJECTED`（须走 `remove + add`），及画布 `createNetFlag('GND')` 挂起（须传 `'Ground'` 或走 Source `addNetFlag`）。
  - 新增 **`PC-07`**：记录 `pcb_PrimitivePour.create(..., preserveSilos=false, ...)` 去孤岛可能剥离密线口袋内孤立缝合地孔并触发 DRC `Connection Error`（铺铜重建后须立即跑 `drc_check.py` 闭环确认）。
  - 补全 `pcb_PrimitivePour.create` 9 参数精确签名与 `cli_client.py exec <file>`、`lceda-pro doc api <Class> <method>` 速查用法。

## [0.37] — 2026-12-14（吸收实战布线与电源/审图精华：Boost 计算器 + 同心叠孔/贴片盘中孔守卫 + 成束布线退回与样板辨错）

### 新增确定性脚本能力（零裸阈值）

- **`scripts/hw_calc.py` + `data/hw-calc-constants.json`**：新增 `boost-inductor` 子命令，按最坏最低输入电压计算升压占空比、输入平均/峰值/有效值电流、输出电容纹波电流 $I_{Cout,rms}$、推荐防饱和 $I_{sat}$，拦截 `ILIM(max) < I_peak` 限流塌陷（`BLOCK`），并对 `D > 0.85` 高占空比与异步 Boost 关断直通输出提示；同步补入 `SKILL.md` 速查命令与红线 #8。
- **`scripts/pcb_routing_guard.py` + `data/design-rules.json`**：
  - `LIVE_ROUTING_JS` 补采贴片焊盘尺寸与旋转角（`width_mil/height_mil/rotation`）；
  - `check_routing_angles` 新增两项 DFM 预警：`PCB.ROUTE.CONCENTRIC_VIA`（间距 `≤ 0.05 mm` 重叠/异规格同心过孔）与 `PCB.ROUTE.VIA_IN_SMD_PAD`（普通过孔落入非散热贴片焊盘开窗吸锡风险，自动豁免 `≥ 2.0×2.0 mm` 散热焊盘）。

### 领域知识与工程工法补全

- **`references/pcb-placement.md`**：补齐成束布线边界法（首尾通 ≠ 中间通）、穿焊盘净空验算与遇阻 5 步退回表（含“两侧均断时打孤立地孔无效”）、低速差分克制原则、开关电源三拓扑（Buck/Boost/四开关 Buck-Boost）首要换流环与 SW 铺铜边界、以及功率过孔迎流横排与“盖油 ≠ 盘中孔树脂塞孔盖帽”边界。
- **`references/schematic-review.md`**：补齐开源样板辨错与四类防误判（图板一致 ≠ 电路正确、去耦撞车、相似网名/相邻负端禁强行并网、多指标分别验收）及半桥驱动接线与未上电/复位/下载/断口四工况安全验收。

### 回归测试

- `tests/run_tests.py` 新增 **V37A–V37D**（`boost-inductor` 正常/高占空比 WARN/限流跌落 BLOCK、`PCB.ROUTE.CONCENTRIC_VIA`、`PCB.ROUTE.VIA_IN_SMD_PAD` 含散热 EPAD 豁免、CLI 全量诊断）；主回归 341 → **345** 项全绿（B07 零裸阈值与 38 项 Agent Skills 规范校验全过）。

## [0.36] — 2026-12-14（布线规则稳定性 × 效率深度优化：分级校准长 45° 斜线 + 悬空残线/回流地孔/双层割地/过多过孔守卫）

### 规则校准与新增稳定性/效率自动守卫

- **`data/design-rules.json`**：
  - 将 `pcb.routing.max_45_chamfer_len_mm` 校准为 `10.0 mm`、`long_45_diagonal_severity` 调整为 `WARN`（避免误杀 5–8mm 开关最短回路与密脚/排针 45° 扇出，同时仍对跨区长斜拉线给出预警）；
  - 新增四项全数据化守卫阈值：`check_dangling_stubs`/`dangling_stub_severity`（`BLOCK`）、`check_via_return_gnd`/`max_signal_via_to_gnd_mm`（`5.0 mm`，`WARN`）、`check_ref_plane_cut`/`bottom_ref_layer_max_trace_mm`（`15.0 mm`，`WARN`）、`check_excessive_vias`/`max_signal_net_vias`（`4`，`WARN`）。
- **`scripts/pcb_routing_guard.py`**：
  - `LIVE_ROUTING_JS` 补采 `pcb_PrimitiveArc` 圆弧端点与通孔焊盘 `is_th` 标识并输出 `complete_topology: true`；
  - `check_routing_angles` 新增四项硬件稳定性与效率检测：
    - `PCB.ROUTE.DANGLING_STUB`（`BLOCK`）：完整板级拓扑下拦截未接焊盘/过孔/圆弧/同网铺铜的悬空死端铜线头（消除开路反射与单极 EMI 天线）；
    - `PCB.ROUTE.VIA_NO_RETURN_GND`（`WARN`）：检测信号换层过孔 `> 5.0 mm` 内无回流 GND 过孔或地通孔焊盘；
    - `PCB.ROUTE.REF_PLANE_CUT`（`WARN`）：仅对双层板（无内层图元）且底层有 GND 铺铜的板卡预警 `> 15.0 mm` 非地割地长线，四层及以上板零误报；
    - `PCB.ROUTE.EXCESSIVE_VIAS`（`WARN`）：检测非电源/地信号网换层过孔 `> 4` 颗（防“缝纫机式”过度换层）。
- **`references/pcb-placement.md` + `SKILL.md` + `references/stage-approvals.md` + `scripts/workflow.py` + `data/known-pitfalls.json` + `tools/gen_flow_doc.py` + `README.md`**：补齐层向正交规划、3W 间距与跨层 90° 交叉、菊花链拓扑、焊盘轴向对称直出、泪滴与限长缩颈等稳定性 × 效率布线准则并同步 `docs/workflow.html`。

### 回归测试

- `tests/run_tests.py` 更新 `V35C/V35D` 并新增 **V36A–V36E**（悬空残线与圆弧/铺铜豁免、信号过孔回流地孔距离、双层割地 vs 四层板不误报、单信号网过多过孔 vs 电源地网豁免、CLI 全量诊断格式化）；主回归 336 → **341** 项全绿（B07 零裸阈值与 38 项 Agent Skills 规范校验全过）。

## [0.35] — 2026-12-14（PCB 走线硬规则增强：短线正交 0°/90° 为主 + 拐角 45° 短切角，禁止任意角度斜线与长 45° 斜拉线）

### 布线守卫与规范升级

- **`data/design-rules.json`**：在 `pcb.routing` 新增全数据化阈值（零裸阈值）：`forbid_non_45_angles`、`non_45_angle_severity`（默认 `BLOCK`）、`orientation_tol_deg`（`2.0°`）、`orientation_min_len_mil`（`2.0 mil`）、`forbid_long_45_diagonals`、`long_45_diagonal_severity`（默认 `BLOCK`）与 `max_45_chamfer_len_mm`（`4.0 mm`）。
- **`scripts/pcb_routing_guard.py`**：
  - `check_routing_angles` 支持 `unit=pcb_mil|mm` 坐标缩放，并在既有零锐角（`PCB.ROUTE.ACUTE_ANGLE`）与零 90° L 形直角（`PCB.ROUTE.RIGHT_ANGLE`）基础上新增两项硬阻断：
    - `PCB.ROUTE.NON_45_ANGLE`：拦截长度 `≥ 2.0 mil` 且偏离 `0° / 45° / 90° / 135° ± 2°` 的任意角度斜拉线（Polyline `ARC` 圆弧不受影响）；
    - `PCB.ROUTE.LONG_DIAGONAL`：按同网同层同斜率合并首尾相连的共线 45° 线段，拦截连续长度 `> 4.0 mm` 的长 45° 斜拉线（防止拆成多段共线短斜线绕过检查）。
- **`SKILL.md` + `references/pcb-placement.md` + `references/pcb-rules.md` + `references/capabilities.md` + `references/stage-approvals.md` + `scripts/workflow.py` + `data/known-pitfalls.json` + `tools/gen_flow_doc.py` + `README.md`**：统一同步“短直横平竖直（0°/90°）为主干 + 拐角 45° 短切角（≤4.0mm）或圆弧”的 P3/P4 走线规范与 `docs/workflow.html`。

### 回归测试

- `tests/run_tests.py` 新增 **V35A–V35D**（4 项走线方向与 45° 短切角回归：合法短线正交+45°短切角、任意角度斜线阻断、单段/拆段长 45° 斜线阻断、圆弧 `ARC` 与 `unit=mm` 兼容）；主回归 332 → **336** 项全绿，38 项 Agent Skills 规范校验全过。

## [0.34] — 2026-12-14（资深硬件工程师全面复查修复：全量产口径 + 物理计算/布线过孔聚类/Gerber几何/多层工艺/替代料硬核升级）

### P0 代码缺陷与物理计算模型修复

- **`scripts/drc_check.py`**：真正实现 `--overwrite` 防覆盖保护，未传 `--overwrite` 且 `--json-out` 目标文件已存在时返回 `BLOCKED(2)` 拒绝覆盖旧证据。
- **`scripts/schematic_aesthetics_guard.py`**：
  - 修复无名导线（`net==""`）合法跨线被误报 `SCH.AESTH.FOUR_WAY_JUNCTION (BLOCK)` 的假阳性（无名线仅按端点重合检测，命名同网线保持中段十字拆分）；
  - 修复负电源符号（`-5V`/`-12V`/`VEE`/`AVEE`/`VNEG` 等）被误判朝向的问题，与 `schematic-layout.md`（负电源朝下）保持一致；
  - 优化 `WIRE_THROUGH_BODY` 避免正常引脚边缘接触段被误判横穿内核。
- **`scripts/gerber_guard.py` + `scripts/bom_cpl_guard.py`**：
  - `_check_copper_edge` 对矩形/椭圆/RoundRect 焊盘改用 `_seg_bbox` 精确计算矩形四边到板框距离（消除长条形板边焊盘被外接圆近似误报 `BLOCK`）；
  - `_check_mask_bridge` 识别刻意合并/重叠连窗并同步输出铜层焊盘最小净距对照嘉立创 LDI 1:1 阻焊口径；
  - `bom_cpl_guard.py` 新增 `BOM.DNP.NOTE`（不贴件提示）与基于 Gerber 板框绝对边界的 `CPL.ORIGIN.OFFSET`（原点偏移提醒）。
- **`scripts/pcb_routing_guard.py` + `data/design-rules.json` + `assets/power-widths.template.json`**：
  - `check_routing_angles` 新增“线段端点落在另一条同网同层线段中段”的 T 接拆点检测，彻底消除 45° 斜线中段 T 接锐角酸蚀陷阱漏报；并支持 `right_angle_severity` 配置（量产默认 `BLOCK`）；
  - `check_power_widths` 升级：在线采集铺铜（仅元信息防 PC-04）避免铺铜供电误报 `NET_UNROUTED`；支持 `allow_branch_max_len_mm`/`branch_min_width_mm` 区分主功率干线与短辅助采样支路；`min_vias` 升级为 3mm 空间换层簇聚类校验（`PCB.POWER.VIA_CLUSTER_TOO_FEW`），拦截全板零散单孔凑数假通过，并新增小孔径过孔载流提醒。
- **`scripts/hw_calc.py` + `data/hw-calc-constants.json`**：
  - `buck-inductor` 补齐电感有效值电流 `i_rms_a`、输入电容纹波电流 `i_cin_rms_a`、最小导通时间 `t_on_min_ns`（可选 `--ton-min-ic-ns` 违例 `BLOCK`）以及按芯片峰值限流保护点 `--ilim-max` 核算防短路饱和 `Isat`；
  - `via-current` 新增 `--drill-mm`/`--plating-um`/`--temp-rise` 按过孔孔壁铜截面积物理估算单孔载流；
  - `ldo-thermal` 新增 `--vdropout` 压差拦截与 `--iq-ma` 静态功耗及小板 `RθJA` 折减估算；`esd-backfeed` 新增 `--vlow-load-ma` 拦截断电域电压顶起；`tvs-chain` 新增裕量过紧与低温 `-40°C` $V_{BR}$ 负漂告警；`crystal-cl` 新增 `--esr-ohm/--freq-mhz/--c0-pf/--gm-ma-per-v` 起振负阻裕量 `GM>=5` 校验；`i2c-pullup` 新增外部已有上拉并联核算；`trace-width` 新增 `--actual-width-mm` 实绘线宽校验与工作温度/IPC-2221 边界说明；
  - 新增 `bulk-cap`（瞬态峰值脉冲本地储能电容压降核算）与 `clearance`（IPC-2221B 中压/高压电气间隙查表与安规升级提示）。

### P1 多层工艺规则、替代料拦截与硬件规范补全

- **`data/jlc-pcb-capabilities.json` + `scripts/rules_check.py`**：
  - 精准拆分 4 层板（不支持 0.4/0.6mm 板厚与 1.5oz 外铜）与 6 层及以上板厚/1.5oz 规则；
  - `rules_check.py` 接入 `process.inner_copper_oz`，4 层及以上板按外层/内层铜厚分别校核，不再拿外层 2oz 极限误杀内层 0.5oz/1oz 走线。
- **`scripts/chip_guard.py` + `assets/chip-card.template.json`**：`compare-sub` 新增拦截工作温度等级收窄（商业级顶工业级）、开关频率偏差 `fsw_khz`、热阻恶化 `r_theta_ja_c_per_w`、静态电流大增 `iq_ua` 与关键引脚序映射 `key_pins` 差异。
- **`scripts/cli_client.py`**：新增进程内 `sessionId` 轻量缓存（会话异常自动清缓存重探），降低分批写入拉起 `session list` 开销。
- **`SKILL.md` + `references/schematic-review.md` + `references/pcb-placement.md` + `references/chip-characteristics.md`**：统一按量产发布标准收口，补齐 USB VBUS ≤10μF 限容、多级浪涌退耦配合（GDT/MOV + 退耦阻抗 + TVS）、LDO 反向倒灌保护、双面回流重器件放顶面/波峰焊避让与测试点量化 DFT 规范。

### 回归测试

- `tests/run_tests.py` 新增 **V34A–V34J**（10 项资深硬件复查回归）；主回归 322 → **332** 项全绿（规范库 33+20 条 0 问题，B07 零裸阈值与 38 项 Agent Skills 规范校验全过）。

## [0.33] — 2026-12-13（三板实改全量收口沉淀：`SC-06`/`SC-07`/`SC-08`/`PC-05` 实战坑 + 焊盘微折线诊断 + 网表同步提示）

### 实战坑固化与脚本增强

- **`data/known-pitfalls.json` + `references/cli-runtime.md` + `references/api-map.md` + `references/schematic-layout.md` + `references/pcb-placement.md`**：
  - 新增 **SC-06**：删建关联 PCB 工程的原理图无名导线会生成新 `$1Nxxxxx` 自动网名，导致 SCH ERC=0 但 PCB 报 `Netlist Error` → 强制在 PCB 跑 `drc_check.py` 核对网表一致并给出 `sch_Netlist.getNetlist()` 对比同步路径；
  - 新增 **SC-07**：`sch_PrimitiveWire.create(pts, net)` 仅主干传一次 `net`（已有 netflag 省略）避免 `ONENETNAME`/`FLAGTONET`，三参 `sch_Drc.check` 须在独立 eval 或 `save()` 后复核避免读缓存；
  - 新增 **SC-08**：`sch_PrimitiveComponent.createNetFlag` 方向须以 `schematic_aesthetics_guard.py` 实测为准，查 BBox 走 `eda.sch_Primitive.getPrimitivesBBox([id])`；
  - 新增 **PC-05**：删锁定铜线前须先 `pcb_PrimitiveLine.modify(id, { primitiveLock: false })`，且同网同层同宽共线 `create` 会被 EDA 自动合并，多轮改线删段前须重读坐标并每轮跑 `drc_check.py`。
- **`scripts/pcb_routing_guard.py` + `data/design-rules.json`**：新增 `pcb.routing.pad_micro_stub_max_len_mil`（`2.0`），对自动布线产生的焊盘吸附微折线违例标注 `hint="pad_micro_stub"`、`stub_track_id` 与 `pad_target`（仍保持 `BLOCK` 退出码 1），CLI 报告直出汇总与收拢指引。
- **`scripts/drc_check.py` + `scripts/cli_client.py`**：`drc_check.py` 对齐 `--overwrite` 参数并对 `Netlist Error` 输出 `SC-06` 同步提示；`cli_client.py` 在 `value is None` 报错中直给顶层 `await + return` 写法提示（勿包无 `return` 的 IIFE）。

### 回归测试

- `tests/run_tests.py` 新增 **V33A / V33B / V33C**；主回归 319 → **322** 项（加专项单测共 **403** 项全绿），38 项 Agent Skills 规范校验全过。

## [0.32] — 2026-12-13（三板实测与实改二次打磨：`netflag` 互重叠守卫、铺铜重建 `PC-04` 与多窗口防误写）

### 实战补齐

- **`scripts/schematic_aesthetics_guard.py`**：新增 `SCH.AESTH.NETFLAG_OVERLAP`（`WARN`），检查 `netflag ↔ netflag` 与 `netflag ↔ 器件本体内核` 重叠，消除旋转电源/地符号后重叠漏检。
- **`scripts/cli_client.py`**：新增 `list_alive_sessions()`，`health` 子命令同步输出全部存活会话的 `sessionId / origin / title`，多窗口（如同时开目标板与参考板）一眼锁定 `JLCEDA_SESSION` 防误写。
- **`references/api-map.md` + `references/cli-runtime.md` + `data/known-pitfalls.json`**：固化 4.1.128 实测铺铜重建接口 `pcb_PrimitivePour.rebuildAllCopperRegions()` 与禁直接 `return` 137KB 多边形陷阱（**PC-04**），沉淀画布 `sch_PrimitiveComponent.modify` 保留封装及 `netflag` 走 `toAsync()/done()` 实测结论，并同步 `export_schematic_evidence.py` 与 `schematic-layout.md` 的 `SC-05` 说明。

### 回归测试

- `tests/run_tests.py` 新增 **SA12**（`netflag` 互重叠与压器件检出）与 **C13**（`cli_client health` 输出多窗口 `sessions` 标题列表）；主回归 317 → **319** 项（加专项单测共 **400** 项全绿）。

## [0.31] — 2026-12-13（原理图视觉美学 SOP + 零配置美观性守卫 `schematic_aesthetics_guard.py`）

### 新增与增强

- **新增 `scripts/schematic_aesthetics_guard.py`**（零前置 `spec` 文件、纯标准库、离线/内置 CLI 只读、零裸阈值，全部阈值存于 `data/design-rules.json` 的 `schematic.aesthetics` 段）：
  - **BLOCK（退出码 1）**：非正交斜线（`NON_ORTHOGONAL_WIRE`）、同网四线十字交叉结（`FOUR_WAY_JUNCTION`，含两正交线中间相交拆点检测）、导线穿器件本体内核（`WIRE_THROUGH_BODY`，引脚边缘接入不误报）、器件重叠（`COMP_OVERLAP`）与器件/文本出页框（`OUT_OF_SHEET`）；
  - **WARN（退出码 0）**：电源/GND 符号偏离正向（`NETFLAG_ORIENTATION`，抓横插/倒插）、文本旋转非 0°/90°（`TEXT_ROTATION`）、文本互压或压器件（`TEXT_OVERLAP`）、导线压字（`WIRE_OVER_TEXT`）、极短碎折段（`ZIGZAG_STAIR`）与页面高占空比（`DENSITY_HIGH`）。
- **重写精炼 `references/schematic-layout.md`**：将实用《原理图视觉美学与排版硬规范》（左→右信号、上→下电源、电源朝上/GND 朝下、去耦齐排、禁四线十字结、平行总线步进、关键设计参数注记、改图顺手整理与 5 秒可读性目视复核清单）前置为主体，将重型多页 JSON 契约退至附录。
- **接入全链路闭环**：挂接入 `SKILL.md` 入口 2、改图 5 步铁律与速查命令，`scripts/workflow.py` 新增 `sch.aesthetics` 白名单任务，并同步 `references/stage-approvals.md`、`references/universal-workflow.md`、`references/capabilities.md` 与 `README.md`。

- **三板真实项目（地磁+倾角 / lora扩展板 / 重量 RBrigSensor）4.1.128 实测校准**：
  - `schematic_aesthetics_guard.py` 适配 4.1.128 `sch_PrimitiveWire.line` 独立 4 元线段格式（消除伪斜线）与基于实测 BBox 的电源/GND 物理朝向判定（兼容不同库符号原生 `rotation=0` 差异，登记为 `SC-05`）；
  - `rules_check.py` 适配 4.1.128 分层规则配置（`form.data.<layer>.minValue` 与 `tables.<layer>.content`，登记为 `DR-03`），三块真实 PCB 规则门禁全部 `9/9 PASS`。

### 回归测试

- `tests/run_tests.py` 新增 **SA01–SA11**（11 项原理图美观性与 4.1.128 实测格式回归）；主回归 306 → **317** 项（加专项单测共 **398** 项全绿）。

## [0.30] — 2026-12-13（独立冷启动二轮审查彻底收口：7 类 P0 几何/规则/替代料/ERC 漏洞 + 全链路口径对齐）

### P0 致命假 PASS 与命令行错配修复

- **`SKILL.md`**：修正 `hw_calc.py fanout-gap` 速查命令参数名（`--x / --y / --width / --gap`），补齐 `LDO/Buck/DC-DC/MCU/SMT/封装/铺铜/阻抗` 等高频触发词，并精确红线 #8 边界。
- **`scripts/gerber_parse.py` + `scripts/gerber_guard.py`**：
  - `_check_copper_edge` 对走线扣除半线宽（`seg_w / 2`）并将 `G36..G37` 铺铜轮廓（`region_segments`）纳入铜到板边测距；
  - `_check_annular` 矩形/椭圆焊盘改按决定破环的短边 `min(w, h)` 计算，且按正片铜层分别匹配取最小焊环；
  - `_check_silk_to_pad` 改为同面配对（`GTO↔GTS` / `GBO↔GBS`）消除正反面误报；自动识别并隔离负片内电层（`.GP<n>` / `%IPNEG*%`）；`_p_rect` 支持第三参数旋转角。
- **`scripts/rules_check.py`**：读取各规则段 `unit` 字段（`mil→mm` / `inch→mm`，未知单位报 `BLOCKED(2)`）；缺当前铜厚核心 `Track` 或 `Safe Spacing` 段时返回 `BLOCKED(2)` 杜绝 2.5oz 等铜厚静默通过。
- **`scripts/pcb_routing_guard.py`**：度 `>=3` 分支节点与焊盘中心节点不再豁免 `<80°` 锐角酸蚀陷阱（仅豁免 90° 直角）并读取 `forbid_acute_angles`/`forbid_right_angle_corners`；`check-placement` 支持实测 `bbox` 边缘净距；`verify-holes` 增加 `net` 与 `kind` 一致性断言；`check-power-widths` 自动 strip 网名空格。
- **`scripts/chip_guard.py`**：`compare-sub` 拒绝空对象假 PASS、新增 `continuous_current_a`/`peak_current_a` 载流缩水阻断、校验替代料手册溯源与 `UNKNOWN` EPAD；`check` 支持 `forbid_surface: ["HASL"]` 前缀匹配 `HASL_LEADED`/`HASL_LEADFREE` 与总线/极性大小写归一化。
- **`scripts/export_schematic_evidence.py`**：`--all-pages` 任一页失败即 `BLOCKED(2)` 不写半成品不回退单页，`project_erc.completed` 按全页聚合严禁写死 `True`；Stub 匹配严格过滤异网顶点（`rank < 2`）；清理过时 docstring。
- **`scripts/spec_check.py` + `data/jlc-pcb-capabilities.json`**：拦截 `NaN`/非法 `layers`/`copper_oz`，捕获 `load_json` 异常返回 `2`，并补齐单层板铜厚规则 `PCB.COPPER.OUTER_SINGLE`。

### P1/P2 工具、封存与文档契约收口

- **`scripts/release.py`**：拦截与保留名（`README.txt`/`manifest.json`/`process.json`/`workflow.snapshot.json`）冲突、强制 `process.json` 已被门禁绑定、支持透传 `--extra-measurements` 并同源生成 `README.txt` 未覆盖说明。
- **`scripts/cli_client.py` + `scripts/drc_check.py` + `scripts/hw_calc.py` + `scripts/bom_cpl_guard.py` + `scripts/export_*.py` + `scripts/spec_drift.py`**：`save` 报错退 `2`、`health` 先打印 `doctor`；`drc_check` 拦截 `cats.count>0` 但明细为空；`i2c-pullup` 增加 UM10204 最大电容（400/400/550pF）拦截并修正 `VDD<2V` 下 `fast_plus` 的 `IOL`；`bom_cpl_guard` 拒绝小数 `Quantity`；`export_gerber`/`export_bom_cpl` 补齐半成品回滚与 `.manifest.json` 防覆盖。
- 同步更新 `assets/process.template.json`（增 `inner_copper_oz`）、`assets/extra-measurements.template.json`（去 8 项已自动反推键、补 SMT 键）、`references/stage-approvals.md`、`references/pcb-placement.md`（补 0.5oz 内层铜厚与 24–60V IPC-2221B 间距）、`references/gerber-export.md`、`references/pcb-rules.md`、`references/universal-workflow.md`、`references/chip-characteristics.md`、`scripts/workflow.py` 与 `tests/trigger_cases.md`。

### 回归测试

- `tests/run_tests.py` 新增 **AU13–AU27**（15 项独立审查专项回归，含 `SKILL.md` 命令行冒烟）；主回归 291 → **306** 项（加专项单测共 **387** 项全绿）。

## [0.29] — 2026-12-13（冷启动全栈审查加固：修复 P0/P1/P2 10 项工程漏洞与契约漂移）

### P0/P1 缺陷修复（Fail-Closed 与物理公式严谨性）

- **`scripts/pcb_routing_guard.py`**：
  - `LIVE_SNAPSHOT_JS` 补采原生 NPTH 孔图元 `pcb_PrimitiveHole`（`kind="hole"` 无条件纳入受保护白名单，不再漏检原生机械孔）；
  - `LIVE_ROUTING_JS` 内层铜过滤收紧为 `15 <= layer <= 44`（严格对齐 `references/units-and-ids.md` `INNER_1..INNER_30`）；
  - `check_placement_constraints` 拒绝重复位号静默覆盖；`check_power_widths` 区分“缺少 `via_centers`/`vias` 证据 → `BLOCKED(2)`”与“过孔数量不足 → `BLOCK(1)`”；`check_routing_angles` 的 `on_via` 增加同网络匹配校验。
- **`scripts/rules_check.py`**：空规则提取（0 项评估）强制返回 `BLOCKED(2)` 杜绝假通过；输出阻焊桥 LDI 1:1 焊盘间距口径与 Gerber 净开窗差值提示。
- **`scripts/release.py`**：`process.json` 声明 `smt` 为 `economy`/`standard` 时，强制要求同时提供并绑定 `--bom` 与 `--cpl`，缺失直接 `BLOCKED(2)`。
- **`scripts/gerber_guard.py`**：支持合法单层板（`layers=1`，仅单面铜+阻焊，不再误报 `GB.LAYERS.MATCH` / `GB.FILE.REQUIRED`）；捕获 `--process`/`--extra-measurements` 读盘与 JSON 错误返回 `BLOCKED(2)`；合并 `--extra-measurements` 时忽略 `_` 说明键与 `null` 模板占位，防止覆盖 Gerber 反推实测值。
- **`scripts/hw_calc.py` + `data/hw-calc-constants.json`**：修正 `i2c-pullup` 按 NXP UM10204 在 `fast_plus`（1 MHz）模式下默认采用 `IOL=20 mA`、以及 `VDD < 2.0 V` 时采用 `VOL=0.2·VDD / IOL=2 mA`；`trace-width` 补充 `voltage_drop_at_recommended_v` 与 `thermal_width_exceeds_drop_limit` 消除歧义，并校验有效物理温度下限。
- **`scripts/chip_guard.py`**：`compare-sub` 补齐 `i2c.addr_7bit` 改址与 `process_constraints` 收紧（新增禁表面处理/禁清洗/无铜禁布层）拦截，并将替代料缺 `epad_net` 归类为 `NEEDS_EVIDENCE(2)`；`check_chips` 拒绝负电流与非正耐压。
- **`scripts/cli_client.py`**：捕获 `exec` 文件缺失等 `OSError` 返回 `BLOCKED(2)` 无 traceback；为 `doctor`/`session list` 设 30s 轻量探活超时；补齐 Windows/Linux 常见安装路径探测。

### P2 文档、路由与口径统一

- 更新 `SKILL.md`（补 `getExportDocumentFile`、`extra-measurements.template.json`、`fanout-gap`、`--round-trip` 与高频触发词）、`scripts/workflow.py`（注册 `release` 任务并标注可直连 EDA 任务）、`references/geometry-evidence.md`（统一退出码口径）、`references/pcb-rules.md`（去重）与 `references/chip-characteristics.md`（同步 10 类替代料比对项）。

### 回归测试

- `tests/run_tests.py` 新增 **AU01–AU12**（12 项冷启动审查专项缺陷注入回归）；主回归 279 → **291** 项（加专项单测共 **372** 项全绿）。

## [0.28] — 2026-12-13（吸收开源手工电源/密脚扇出精华：往返压降、扇出几何、多约束取交集）

### 吸收与增强（零新增文件）

- **`scripts/hw_calc.py`**：
  - `trace-width` 新增 `--round-trip` 选项，按去程+回流双程长度（`2x length_mm`）计算真实往返直流电阻与压降；
  - 新增 `fanout-gap`（`--kind bend|via|lane`）密脚扇出局部几何净距验算：平行线齐转 45° 错位（$e=p(\sqrt{2}-1)$）、交错过孔孔距、以及走线直穿两近孔之间的线-孔净距。
- **`references/schematic-review.md`**：补齐多约束取交集冲突停手原则、异步 Boost `EN=0` 关断直通风险、自举电容禁接地与满占空比刷新核对、并联 MOS 对称驱动与多脚去耦不可复用单颗电容冒充。
- **`references/pcb-placement.md`**：补齐同一电源网内部主干功率铜 vs 采样/辅助细支路分层、铺铜后高亮排查热焊盘单支臂与细铜桥、铜外缘板边净距口径及螺帽/垫片/工具/插拔/线束动态装配空间。

### 回归测试

- `tests/run_tests.py` 新增 **HC14**（`--round-trip` 双程压降与推荐线宽翻倍验证）与 **HC15**（`fanout-gap` `bend`/`via`/`lane` 正常与违例边界）；总计 277 → **279** 项（加专项单测共 **360** 项全绿）。

## [0.27] — 2026-12-13（总工封箱打磨：IR Drop / I2C 上拉 / 电源过孔瓶颈 / 电源树总账 / 跨页与孤铜避坑）

### 新增与增强

- **`scripts/hw_calc.py` + `data/hw-calc-constants.json`**（零新增脚本、零裸阈值）：
  - `trace-width` 新增可选 `--length-mm` / `--max-drop-v` / `--tamb`，同步计算温度补偿铜阻 $R_{dc}$、走线压降 $\Delta V$、损耗与温升/压降联合推荐线宽（抓出“温升不过热但压降超标”的长线隐患）；
  - 新增 `i2c-pullup`（按 NXP UM10204 计算 $R_{p(\min)} \sim R_{p(\max)}$ 区间，总线电容超标导致区间无解直接 `BLOCK`）。
- **`scripts/pcb_routing_guard.py` + `assets/power-widths.template.json`**：`LIVE_ROUTING_JS` 为 `via_centers` 补采 `net` 字段，`check-power-widths` 支持可选 `min_vias` 同步拦截大电流电源网换层单过孔瓶颈（`PCB.POWER.VIA_TOO_FEW` BLOCK）。
- **评审手册与实战坑补全**：`references/schematic-review.md` §4.1 增补**整板电源树与最坏工况电流叠加表**；`references/library-selection.md` 强化“凡改阻容值必重核 C 编号”；`data/known-pitfalls.json` 新增 **SC-04**（多页 `Net Label` 本页作用域坑）与 **PC-03**（`importChanges` 残留孤铜与电源单过孔瓶颈）。
- **清理全部历史遗留**：删除已废弃的单芯片示例 `data/profiles/esp32-board.json`、`references/p0-findings.md` 与 `tests/probes/`，`tools/gen_flow_doc.py` 改用 `argparse`。

### 回归测试

- `tests/run_tests.py` 新增 **PG20**（电源过孔瓶颈拦截）、**HC12**（长线 IR Drop 联合限宽）、**HC13**（I2C 上拉阻值可行/不可行边界），并扩展 `PG11` 校验 `SC-04`/`PC-03`；总计 274 → **277** 项（加专项单测共 **358** 项全绿）。

## [0.26] — 2026-12-13（通用芯片 10 维特性闭环：`chip-characteristics.md` + `chip_guard.py`）

### 新增

- **通用芯片 10 维固有特性审查手册**（`references/chip-characteristics.md`）：从芯片本体物理特性出发，系统覆盖 ① 完整 MPN/后缀与 Silicon Errata、② 供电轨/上电时序/ESR、③ 引脚耐压/5V-Tolerant/ESD 倒灌、④ 复位 Hi-Z 与 Strapping/地址锁存脚、⑤ 关键外围硬约束、⑥ 接口门限/I2C 地址/SAR ADC 源阻抗上限、⑦ 热阻/Exposed Pad 非 GND 陷阱/瞬态峰值电流、⑧ 物理场与制造工艺敏感禁令（磁敏禁含镍 ENIG、气压温湿度禁超声波清洗与三防漆、WLCSP 见光漏电）、⑨ 封装脚序与钢网开窗、⑩ 生命周期与 Pin-to-Pin 替代料隐性差异，并附六大芯片品类速查坑表。
- **标准化《芯片特性卡》模板**（`assets/chip-card.template.json`）：不打包侵权手册原文、不靠记忆编造，要求带 `datasheet_rev` 与 `datasheet_sections` 溯源，供量产板或跨改版项目长期沉淀。
- **离线芯片特性守卫引擎**（`scripts/chip_guard.py`，纯标准库、零裸阈值，阈值存于 `data/design-rules.json` 的 `chip_guard` 段）：
  - `check`：校验手册溯源与 EPAD 电气属性（不默认当 GND），**跨阶段比对芯片工艺禁令 vs `process.json`**（如磁敏禁 ENIG 而工艺填了 ENIG 直接 `BLOCK`，工艺未声明 `surface` 报 `NEEDS_EVIDENCE`），自动拦截同总线 I2C 7-bit 地址冲突，并汇总峰值脉冲电流与清洗/三防漆/遮光/非磁性紧固件/无铜窗/Strapping 提醒；
  - `compare-sub`：Pin-to-Pin 替代料 7 类隐性差异硬拦截（封装、EPAD、EN 极性、反馈基准 `Vref`、`Vin_max` 缩水、`Vin_min` 抬高、最小稳定 ESR 变严）；
  - `export-placement`：一键从 `chips.json` 编译输出与 `pcb_routing_guard.py check-placement` 100% 兼容的 `placement-rules.json`，彻底打通 G1 芯片特性 → P2 布局硬校验闭环。

### 脚本核查加固与回归测试

- 接入 `scripts/workflow.py` 白名单（`chip.check`、`chip.sub`、`chip.placement`），同步更新 `SKILL.md`、`universal-workflow.md`、`capabilities.md`、`validate_skill.py`、`gen_flow_doc.py` 与 `README.md`。
- 全仓 22 个脚本核查修复 5 处边界缺陷：`pcb_routing_guard.py` 补齐 `via_centers` 消除圆形过孔 90° 引出误报（真板 `PCB6` 278 条线实测 PASS）；`chip_guard.py compare-sub` 修复替代料缺字段静默放行漏洞（改 Fail-Closed 报 `NEEDS_EVIDENCE(2)`）并拦截供电/电流倒挂与自引用布局约束；`hw_calc.py` 拦截 DCM `ripple_ratio >= 2`、混传正反算参数与 `bool` 温度；`tools/validate_skill.py` 改用 `argparse` 支持 `--help`。
- `tests/run_tests.py` 新增 **14 项回归测试（CG01–CG12、PG19、HC11）**，覆盖模板端到端联调、磁敏禁 ENIG 冲突拦截、未声明 `surface` Fail-Closed、EPAD 安全、同总线 I2C 撞址、替代料差异与缺字段拦截、过孔中心引出不误报与计算器非法边界拦截；总计 260 → **274** 项。

## [0.25] — 2026-12-13（全链路底层逻辑审计：消除跨文档矛盾、补齐可机读交接闭环与执行优先重构）

### 底层逻辑修正与闭环补全

- **修复任务顺序与白名单脱节**（`scripts/workflow.py`）：将 `rules.check` 所属阶段从误标的 `G4` 纠正回布局前的 **`P1/G3`**（先定尺子再布局布线），并将 `hw.calc`、`sch.evidence`、`sch.spec`、`geom.audit`、`pcb.snapshot`、`pcb.placement`、`pcb.holes`、`pcb.routing`、`pcb.power` 全部注册进白名单 `TASKS`。
- **补齐 G1→P2/P3 可机读交接模板**（`assets/placement-rules.template.json`、`assets/power-widths.template.json`）：让原理图评审与 `hw_calc.py` 的输出不再停留在口头文字，而是直接生成结构化 JSON 喂给 `pcb_routing_guard.py check-placement` 与 `check-power-widths` 硬断言验收。
- **彻底消除跨文档自相矛盾与过时引用**：
  - `references/universal-workflow.md`：删去“取消 L1/L2 试产与 ECO”的旧冲突声明，明确区分 **G1（原理图电气/ERC 冻结 + 产出交接文件）** 与 **G2（入板前库/封装/MPN 锁定门）**，并显式区分 **★必做核心检查** 与 **○可选深度检查**（`schematic_spec_check`/`geometry_audit` 按需启用，不强迫小板手写长模板）；
  - `references/capabilities.md` 与 `references/pcb-rules.md`：统一口径——确认 `hw_calc.py` 提供确定性工程公式估算、`bringup-and-eco.md` 提供调试与 ECO 规程，同时明确其不替代 3D EM/热仿真与实机认证；统一全脚本 `0 / 1 / 2` 退出码语义；
  - `references/units-and-ids.md`：清理过时的 `easyeda-api/references/enums/` 引用，改为指向内置 CLI `doc api`；
  - `README.md`：清理历史 v0.1/v0.10.0 过时残留与错误声明，全面对齐 v0.25 四层架构。
- **重构 `SKILL.md` 为执行优先的 90 行精炼总控**：去掉给维护者看的元架构说明与特定 MCU 模板噪音，直接以 **Step 0 入口分诊与高风险拦截 → 5 条端到端主链路 → EDA 写操作 5 步事务铁律 → 10 条硬红线** 驱动 AI 执行。

### 回归测试

- `tests/run_tests.py` 新增 **W29**（验证 `workflow.py` `TASKS` 覆盖全部核心脚本且 `rules.check` 位于 `P1/G3`）与 **PG18**（验证 `assets/placement-rules.template.json` 与 `assets/power-widths.template.json` 模板与 `pcb_routing_guard.py` 契约严格一致）；总计 258 → **260** 项。

## [0.24] — 2026-12-13（对标 GitHub 同类高星硬件 Skill 的四层高阶架构升级）

### 新增

- **确定性通用硬件工程计算引擎**（`scripts/hw_calc.py` + `data/hw-calc-constants.json`，纯标准库、零裸阈值）：消除 LLM 心算误差，支持 `trace-width`（IPC-2221 外/内层载流线宽）、`ldo-thermal`（功耗/结温 $T_j$/热裕量分级）、`divider`（正算/反求分压电阻）、`buck-inductor`（电感量/峰值电流/建议 $I_{sat}$）、`rc-filter`（$f_c$/$\tau$/10–90% 上升时间）、`esd-backfeed`（跨电源域 ESD 倒灌电流）、`tvs-chain`（五阶钳位链不等式校验）、`crystal-cl`（晶振负载电容与匹配电容互算）、`via-current`（并联换层过孔数估算）。
- **布局块级距离约束与后布线电源线宽语义审计**（`scripts/pcb_routing_guard.py`）：
  - `check-placement`：在布局落盘前/后确定性校验 `near`（`dist_mm <= max_mm`）与 `apart`（`dist_mm >= min_mm`）空间约束（支持离线 JSON 与内置 CLI 在线直读器件坐标）；
  - `check-power-widths`：弥补原生 DRC 放过“电源线误画成细信号线”的经典盲区，按声明的电源/大电流网络最小线宽逐段审计实际铜线宽（含未布线检测）。
- **高风险硬件安全升级边界与首版 Bring-Up / ECO 闭环规范**（`references/bringup-and-eco.md`）：明确高压/市电、锂电池/BMS、医疗/车规/航空/特种设备安全关键系统及 RF/EMC 认证域的强制人工签审升级边界；补齐冷态排查→限流上电→电源纹波/时序→最小系统→ECO 四要素回写的全生命周期闭环。

### 架构升级与回归测试

- **`SKILL.md` 四层通用硬件架构**：显式确立「路由与安全边界层 → 确定性计算与守卫引擎层 → 按需领域知识库层 → 缺陷注入自测层」的长期演进框架，保持零外部桥接、不触碰下单/上传、薄入口与单篇 `< 20KB` 的工程优势。
- **`tests/run_tests.py`**：新增 **14 项回归测试**（`HC01–HC10` 覆盖 `hw_calc.py` 全部 9 类计算及违例/非法输入拦截，`PG14–PG17` 覆盖 `check-placement` 与 `check-power-widths` 正常放行与违例阻断）；总计 244 → **258** 项。

## [0.23] — 2026-12-13（通用全领域硬件工程架构重构 + 锐角蚀刻陷阱守卫）

### 通用化重构

- **`SKILL.md` 四模式任务路由**：从“仅制板导出门禁”升级为**通用电子硬件工程与嘉立创EDA 总控 skill**，按任务直达四类工作模式——**A 方案选型与电路计算**（无需强跑 G1–G5）、**B 原理图评审与改图（EDA/网表BOM/独立 PDF）**、**C 内置 CLI 驱动与生产级 PCB 设计**、**D 制板工艺 DFM 复核与 G1–G5 本地封存**；全部模式共享十条硬红线与 Fail-Closed 边界。
- **`references/schematic-review.md` 全领域七大模块评审**：脱离单一板型案例偏置，系统覆盖 ① 电源架构/功耗与无源降额（LDO/Buck·Boost/BMS·防反接/MLCC DC Bias/电解·钽/PPTC）、② 数字核心/复位/时钟/Hi-Z 默认安全态与调试、③ 外部接口与钳位链（USB·Type-C/RS-485·CAN/Ethernet/I2C·SPI·UART）、④ 跨电源域时序与 ESD 倒灌电流、⑤ 功率驱动/感性负载续流/开尔文采样与安规、⑥ 精密模拟/物理场传感器/射频匹配、⑦ 完整 MPN+封装后缀与绝对最大值纪律，以及全领域《跨阶段 PCB 物理约束交接表》。
- **`references/pcb-placement.md` 通用生产级 PCB 规范**：补齐双层/四层及以上叠层与回流参考平面、阻抗控制、大电流与开关环路/热过孔/安规爬电、高速/射频/磁敏·MEMS 隔离，以及 DFM/DFA/DFT（防立碑热对称、Mark 点、测试点、极性与版本丝印）。
- **清理过时引用与冲突边界**：重写 `tests/trigger_cases.md`（原理图 PDF 评审、CLI API 查询、叠层/布局/布线与选型计算均列为正例，消除旧的路由冲突）；清理 `references/api-map.md` 中过时的外部 `easyeda-api` 字典引用，统一指向本机客户端渐进 `doc api` 与 `SCH_Source*` / Barrier 接口。

### 守卫增强与回归测试

- **`scripts/pcb_routing_guard.py` + `data/design-rules.json`**：`check-routing` 新增**锐角蚀刻陷阱检测**（`PCB.ROUTE.ACUTE_ANGLE`，`< acute_angle_max_deg` 默认 `< 80°`），与 `PCB.ROUTE.RIGHT_ANGLE`（`80°–100°`）共同守卫布线质量；阈值全数据化、零裸阈值。
- **`tests/run_tests.py`**：新增 **PG12**（45° 锐角酸蚀陷阱 → `PCB.ROUTE.ACUTE_ANGLE` BLOCK）与 **PG13**（135° 标准倒角与 180° 共线续接 → PASS）；总计 242 → **244** 项。

## [0.22] — 2026-12-13（单一全能融合：原理图电气评审 + CLI/Source API 规范 + 生产级 PCB 布局布线守卫）

### 新增

- **原理图电气与可靠性评审手册**（`references/schematic-review.md`）：吸收原厂手册证据纪律与工程评审实战经验，新增输入分级（T1 网表+完整 BOM > T2 > T3 PDF）、**五问工况前置门禁**、**同项目兄弟板基线比对与双方案机制**、量化降额与避坑清单（MLCC 耐压/DC Bias、PPTC 温降/$R_{1\max}$、TVS 钳位链与 RS-485 `-7V..+12V` 共模窗口、LDO ESR 稳定性、跨电源域倒灌电流、MCU 复位高阻态总线安全下拉、完整 MPN+封装后缀严控），以及 G1 必出的《跨阶段敏感器件 PCB 约束交接表》（覆盖磁力计无铜窗/避开含镍 ENIG/非磁性螺丝/Set-Reset 零过孔、MEMS 远离热源、功率/485 隔离）。
- **PCB 机械孔白名单与零 90° 直角布线守卫**（`scripts/pcb_routing_guard.py`）：纯标准库、离线 JSON 与内置 CLI 只读双模式、阈值全数据化至 `data/design-rules.json`（零裸阈值）：
  - `snapshot`：冻结受保护机械孔白名单（锁定对象 / 定位孔 / 孔径 ≥ `mechanical_hole_min_drill_mm` 的无网络机械孔）；
  - `verify-holes`：清线/布局/布线后断言机械孔数量、坐标、孔径与锁定状态 100% 一致；
  - `check-routing`：扫描同网络同层铜线与折线（含 `raw_polygon`），断言二阶拐点零 90° L 形直角（不误报 T 接与焊盘中心引出）。
- **4.1.128 实战坑入库**（`data/known-pitfalls.json`）：新增 **SC-01**（`sch_SourcePrimitiveComponent.update` 移动丢封装）、**SC-02**（`add({name})` 泛名命中纯符号）、**SC-03**（`sch_SourcePrimitiveWire.add` 不自动合并端点）、**PC-01**（`clearRouting()`/删过孔误删无网络定位孔）、**PC-02**（90° 直角与外伸焊盘全包络忽略）。

### 融合与升级

- **`references/cli-runtime.md`**：吸收渐进式 `doc` 文档查询纪律（`--search` → `--class-name` → `--method-name`，禁裸跑全量命名空间）、`SCH_Source*` 优先与等待栅栏（`waitForPersistReady` / `waitForAllDocsConsistent`）、会话所有权与 4.1.128 避坑要点。
- **`references/pcb-placement.md`**：补齐生产级布局布线红线（机械孔白名单前后对账、全包络 `max(本体, 外伸焊盘, courtyard)` 防碰撞、敏感电路物理隔离落地、零 90° 直角、丝印收尾规范）。
- **`SKILL.md` / `universal-workflow.md` / `stage-approvals.md` / `capabilities.md`**：统一入口触发词与 G1–G4 汇报最低要求，使单一 `ai-jlceda` skill 覆盖原理图评审、CLI 驱动、PCB 布局布线与制板门禁全流程。

### 回归测试

- `tests/run_tests.py` 新增 **11 项测试（PG01–PG11）**，覆盖 45° 倒角放行、90° 线段/折线检出、跨层/异网/T 接/焊盘中心不误报、机械孔冻结与删孔/偏移/改径/解锁检测、覆盖保护及新踩坑条目校验；总计 231 → **242** 项。

## [0.21] — 2026-12-12（拆 `schematic_spec_check._audit`，零行为改动）

### 重构

- `_audit` **254 行 → 15 行编排**，拆为 `_Ctx` + 7 个检查函数：

| 函数 | 职责 |
|---|---|
| `_Ctx` | 共享上下文（spec/evidence + 解析结果 + 遍历累积的 5 个字典 + issues） |
| `_validate_inputs` | schema/unit/作用域/采集来源；解析 pages/modules/components/interfaces/required/layout |
| `_check_modules` | 模块合法性（页/父/重复）+ 元件引脚规格 |
| `_check_page_sets` | 正式页集合一致 |
| `_walk_items` | 逐页图元：BBox/模块归属/接口/标题/Stub/元件归属（最大块 78 行） |
| `_check_module_frames` | 模块边框与标题 |
| `_check_components` | 元件集合 + 逐引脚校验 + Stub 指向 |
| `_check_interfaces` | 接口登记 + 跨模块导线 + 归属回查 |

- 手法同 0.10：函数头局部绑定、函数体原样搬、函数尾写回 ctx；`issue` 闭包改为 `ctx.issue`。

### 零行为改动验证

- 231/231 回归（含 **24 项 S 测试**全过）。
- 真实原理图单页：BLOCK 0 / NEEDS_EVIDENCE **54** / WARN 2（与拆分前逐项一致）。
- 多页：BLOCK 0 / NEEDS_EVIDENCE **69** / WARN 3（一致）。
- AST 静态检查：无未绑定名字（首轮补 `pages`，二轮一次补齐 `expected/gap/required/interfaces/items/padding/modules` 8 个）。

## [0.20] — 2026-12-12（`--strict` 真板验证 + 修复静默失效的解包 bug）

### `--strict` 真板验证（补齐"可交付"缺项之一）

| 模式 | 退出码 | 结论 |
|---|---|---|
| 非 strict（partial） | **0** | 声明范围内无阻断 |
| strict | **2** | 8 条 NEEDS_EVIDENCE → BLOCKED，不得视为通过 |

8 项缺证据的构成：**5 项明确不评估**（线距/焊盘距/丝印字高/阻焊扩展/无铜孔焊环）+ **3 项包内确实没有**（无 NPTH 文件、无槽、掩膜扩展需层配对）。

### 修复：解包少一层导致提示静默消失

- **现象**：`notes` 里应有「包内只有金属化孔、没有 NPTH 文件」却从未出现。
- **根因**：`ctx.parsed` 是 `{文件名: (kind, data)}`，遍历需**三层解包** `for n, (k, d) in ...`，写成了 `for (k, d) in ...` → `_k` 拿到的是文件名，`_k == "drill"` **恒为假**，条件永远不成立。
- **加重**：同段的 `any(d["slot_count"] ...)` 也写错，但过滤后为空使 `any()` 返回 False，**碰巧让"无槽"提示正确出现**——一真一假，更难发现。
- **修复**：补全解包层次；新增 **GG25** 守护（缺 NPTH/槽 时必须给出明确说明，不能只说"缺实测值"）。

测试 230 → **231**。

## [0.19] — 2026-12-12（补算插件孔间隙 + 结构检查补防）

### 新增测量

- **`min_th_hole_gap`（插件孔孔边间隙）**：与过孔同构的两两孔边距离，由 `coverage.none` 移入 `gerber`。真实板得 **0.65mm**，`PCB.TH.HOLE_GAP` 的"待证据"消失。
- **`min_mask_expansion` 明确不做**：需 GTL↔GTS 层间配对，**配错层会产出假数据**（比不报更糟），reason 已改为"收益低于风险"。UNCOVERED 6 → **5**。

### 结构检查补防（32 → 36 项）

| 新检查 | 防什么 |
|---|---|
| SKILL 版本 == CHANGELOG 最新条目 | **升版本漏写 CHANGELOG**（本版自己就犯了一次，被当场抓住） |
| `sch_Drc.check` 必须三参 `(false,false,true)` | 回退成无参 → 只返布尔 → 误判 ERC |
| 引脚几何走 `getAllPinsByPrimitiveId` | 回退成 `sch_PrimitivePin.getAll`（恒为空） |
| wire 顶点单独存 `wire_verts` | 回退成把 `line` 当单段 → Stub 大面积失配 |

后三项即报告中的 **R5（API 参数误用）** 的静态守护。

测试 229 → **230**（GG24 插件孔间隙）。

## [0.18] — 2026-12-12（原理图多页支持）

### 新增

- **`export_schematic_evidence.py --all-pages`**：用 `dmt_EditorControl.openDocument(页uuid)` 逐页采集，`try/finally` 保证采完切回原页；页列表取自 `dmt_Project.getCurrentProjectInfo()` 的 `schematic.page[]`。
- spec 草稿支持多页：pages / components 汇总所有页，**模块每页一个占位**（模块是页级的）。

### 修的两个坑

| 现象 | 根因 | 处理 |
|---|---|---|
| `COMPONENT.OWNER ×40`（BLOCK） | 把两页 40 个元件全归到 P1 的占位模块；`module.page_id` 必须与图元所在页一致 | 每页各出一个 `unassigned-<页>` 模块 |
| `STUB.PIN ×2`（BLOCK） | 给 `no_connect=true` 的引脚也生成了 Stub | 只为「连网且非 NC」的引脚生成 |

实测两页（P1 33 元件 + P2 7 元件）：BLOCK 0、NEEDS_EVIDENCE 69、WARN 3（ERC 合并）。测试 228 → **229**（ES8）。

## [0.17] — 2026-12-12（原理图通用性打磨）

- **coverage 七类全覆盖**：`component/label/wire/stub/port/section/annotation` 全部 `complete=true`，**查过且为零就 `count:0`**（契约：零对象也须声明）。`COVERAGE.INCOMPLETE ×3` 全消。
- **模块标题反查**：spec 的 `modules[].title` 与图上文本完全相同时，认定为 `role=module_title` 并归属该模块（只在 spec 声明后才认，不猜）。MODULE.MISSING 49 → 43。
- 测试 226 → **228**（ES6/ES7）。

## [0.16] — 2026-12-12（推翻错误结论：原理图全部可采集）

### 三个更正（此前结论错误）

| 此前结论 | 真相 |
|---|---|
| 引脚坐标不可得，Stub 无法生成 | `sch_PrimitiveComponent.getAllPinsByPrimitiveId(compId)` 返回 `x/y/pinNumber/pinLength/rotation/noConnected` |
| ERC 只有布尔 | `sch_Drc.check(strict, userInterface, includeVerboseError)`，**第三参必须 true** 才返回详情；无参调用口径不同会误判 |
| `wire.line` 是单段 | 是**折线顶点序列** `[x1,y1,x2,y2,…]` |

### 实现

- Stub 自动生成（引脚坐标 + rotation + pinLength，有向引出段，`component_key=ref.subpart`）
- ERC 真实分级计数；原生 NC 用 `noConnected`
- wire 保持整条 + 另存 `wire_verts` 供匹配（拆段会让 MODULE 问题从 49 爆到 157）

**真实页**：BLOCK 2（误判）→ **0**，NEEDS_EVIDENCE 300 → **57**。测试 224 → **226**（ES4/ES5）。

## [0.15] — 2026-12-12（原理图：导线按网络归属模块）

### 新增

- **导线按网络归属**：同一 `net` 的元件若都在同一模块，该 net 的导线归此模块；跨模块 net 留空（本应登记 `interface`）；`net` 为空的导线留空（未连网，不硬塞）。
- 真实页效果：`MODULE.MISSING` **72 → 49**。剩余 49 = 37 条空 net 导线 + 6 条跨页网络（RW485/U1TX/U1RX）+ 6 个标注，均为**合理留空**。

### 为什么不用几何推断

查实原理图**没有矩形模块框**（`sch_PrimitiveRectangle` 0 个、circle 0 个），且 spec 的 `modules` 只有 id/title/page_id/parent_id/frame_required/title_required，**没有 bbox 字段**。按几何归属无从依据，改用网络归属（更可靠，且与契约的 interface 语义一致）。

新增回归 **ES3**（单模块 net 归属 / 跨模块留空 / 空 net 留空），测试 223 → **224**。

## [0.14] — 2026-12-12（补全原理图链路：采集 → 复核）

### 背景

skill 的链路是 G1 原理图 → G2 库 → G3 布局 → G4 PCB → G5 导出。此前 PCB 侧是「`export_gerber` → `gerber_guard`」全自动，**原理图侧只有检查器 `schematic_spec_check`，缺"采集"这一环**——文档明写"没有随包的已验证自动采集器"，调用方得自己写 JS 再手工整理证据。G1 门禁因此形同"口头确认"。

### 新增：`scripts/export_schematic_evidence.py`

用内置 CLI 只读采集当前原理图页，产出符合《归一化证据 v1》契约的 `readback.json`：

| 采集项 | 来源 |
|---|---|
| 元件（位号 / BBox / 模块归属） | `sch_PrimitiveComponent.getAll()` + `sch_Primitive.getPrimitivesBBox` 逐个实测 |
| **全量引脚（number / net）** | `sch_Netlist.getNetlist()` 的 `pinInfoMap` |
| 导线（segment / net / BBox） | `sch_PrimitiveWire.getAll()`（bbox 按 lineWidth 扩边，避免退化框） |
| 标注（content / BBox） | `sch_PrimitiveText.getAll()` |
| 页框 BBox | sheet 元件的实测框 |
| 原生 ERC | `sch_Drc.check()`（**只有布尔**） |
| spec 草稿 | `--spec-out`：引脚来自实测，模块/布局留占位 |

### 真实原理图验证（33 元件 / 108 引脚 / 66 导线 / 6 标注）

跑通「采集 → `schematic_spec_check`」，检查器正确识别 **BLOCK 2（ERC 未通过）** 与 NEEDS_EVIDENCE（Stub 104 / 模块归属 72 / 覆盖声明 7 / 未解析引脚 4 / 目视记录 1）。

### 修复的 3 个接口适配问题

| 问题 | 原因 | 处理 |
|---|---|---|
| `INPUT.INVALID: 需要非空字符串` | 原理图 `doc.name` 为空 → `schematic_id=None` | 用 `doc.uuid` 兜底（`35547ce…`），保证非空 |
| `PIN.NC_UNKNOWN ×104` | 网表引脚**没有 no_connect 字段** | 用逻辑蕴含：**已连网 ⇒ 必然不是主动 NC**（`no_connect:false`）；net 为空则留 `None` 报待证据，不冒充 |
| `ERC.INVALID ×8` | 检查器要求 fatal/error/warning 整数，`sch_Drc.check()` 只给布尔 | 检查器新增 `counts_unavailable` 分支：false→`BLOCK ERC.ERROR`，true→`NEEDS_EVIDENCE ERC.COUNTS`（明示分级不可得），保留原整数形式 |
| `MODULE.DUPLICATE ×5（BLOCK）` | 把所有 Text 都标 `module_title`，5 个标题落同一模块 | Text 一律按 `annotation` 采，不冒充模块标题 |

### 诚实的边界（仍报 NEEDS_EVIDENCE，不假装通过）

- **Stub（已查实不可自动采集）**：引脚坐标拿不到 —— `sch_PrimitivePin.getAll()` 返回 **0**（引脚不是独立图元）、元件对象无 `pins` 字段、`lib_Symbol.getGeometry(libraryUuid, symbolUuid)` **返回 null**。没有引脚坐标就无法生成"引脚→导线"的引出段，故如实报 `STUB.MISSING`，不猜坐标。
- **模块归属（导线/标注）**：需 spec 定义模块几何范围后按 bbox 推断，未实现。
- **目视记录**：必须人工提供总览/局部图，工具只验证记录结构。
- **引脚 NC**：net 为空的 4 个引脚保持未知（网表无 no_connect 字段）。
- 以上边界已写入 `references/schematic-layout.md` 与 `SKILL.md`，避免后来者重复踩坑。

测试 221 → **223**（ES1 采集组装、ES2 spec 草稿）。

## [0.13] — 2026-12-11（逐项验收：补齐 4 个无测试覆盖的检查项）

### 逐项验收结果

| 层 | 项 | 结果 |
|---|---|---|
| A 脚本 | 14 个 `--help` | 14/14 ✓ |
| B Gerber 检查 | 13 个 `GB.*` | 13/13 有测试覆盖 ✓ |
| C 几何测量 | 15 项可反推 | 全部有实现与测试 ✓ |
| D BOM/CPL 检查 | 21 个 | 21/21 覆盖 ✓ |
| E 规则库 | 29 条 / 24 key | 15 gerber + 3 process + 6 none，无遗漏 ✓ |
| F UNCOVERED | 6 项 | 由数据生成，文案完整 ✓ |
| G 数据文件 | 8 个 JSON | 全部可加载，每条规则有来源 ✓ |
| H 回归/结构/数据 | — | 221/221、32/32、0 问题 ✓ |

### 补齐的 4 个盲区（此前有实现、无测试）

| 检查项 | 新增测试 | 说明 |
|---|---|---|
| `GB.FMT.CONSIST` | GG22 | 各层坐标格式不一致（2:6 vs 4:5）→ BLOCK |
| `GB.OUTLINE.EMPTY` | GG23 | 板框无任何线段 → BLOCK |
| `BOM.DES.DUP` | K38 | 两行 Designator 完全相同 → BLOCK |
| `CPL.UNIT.MIL_SUFFIX` | K39 | mil 单位但某行坐标无后缀 → BLOCK |

测试 217 → **221**。

### 顺带修正

- HTML 内嵌测试数从 217 更新为 221（此前新增测试后未重新生成）。
- 测试 ID 冲突两次（K33/K34 与 K35/K36 均已被占用）→ 改用 K38/K39，并做全局唯一性检查（仅 C04/C07 为互斥双分支，属正常）。

## [0.12] — 2026-12-11（架构第 3 步之二：aperture 表驱动 + 未识别宏告警）

### 重构

- **aperture 解析改为表驱动**：`SHAPE_PARSERS = {"C", "R", "O", "Rect", "RoundRect"}`，每个形状一个纯函数（`_p_circle` / `_p_rect` / `_p_roundrect`），不再用 if/elif 硬编码。新增宏只需加一行注册。
- **未识别宏显式告警**（关键）：`parse_gerber` 记录 `unknown_shapes`（哪些宏不认识）与 `unknown_flash`（用了这些宏的开窗数），`_parse_all` 报 **`GB.APERTURE.UNKNOWN` WARN**：
  > `GTS 有 1 个开窗使用未识别的 aperture 宏 ['Polygon']：这些开窗未计入阻焊桥/丝印等几何检查，结果可能不完整`

  这把分析报告里的 **R3 风险（静默 0 尺寸导致漏报）从"隐式"变成"显式"**——宁可告诉用户"这项可能不完整"，也不能让他以为算过了。

### 验证

- 217/217 回归（新增 **GG21**：构造 `Polygon` 未识别宏，必须报 WARN 且消息含宏名）。
- 真实板全部 aperture 均可识别（C/R/O/Rect/RoundRect 已覆盖 EasyEDA 4.1.128 的常用宏），数值 11 项逐位一致。
- 结构 32/32、数据自检 0、privacy 0。

## [0.11] — 2026-12-11（架构第 3 步之一：UNCOVERED 数据化）

### 重构

- **规范库新增 `coverage` 段**（`data/jlc-pcb-capabilities.json`），把 24 个规则 key 显式归类：
  - `gerber`（15）：可由 `gerber_guard` 从文件反推
  - `process`（3）：`copper_oz` / `surface` / `thickness_mm`，由用户声明
  - `none`（6）：不评估，每项带 `label` 与 `reason`
- **`UNCOVERED` 改为由数据生成**（`_load_uncovered()`），代码里不再手写清单——规则库成为唯一真源，结构上不可能再出现"静默漏项"。
- **回归升级**：
  - `GG19`：规则库每个 key 必须在 `coverage` 的 gerber/process/none 中有归属，且不得有多余项（数据自洽）。
  - `GG20`：`UNCOVERED` 必须与 `coverage.none` 完全一致（防止代码与数据漂移）。
  - 测试 215 → **216**。

### 零行为改动验证

- `UNCOVERED` 仍为 6 项、文案逐字一致；215→216 全过；结构 32/32、数据自检 0、privacy 0。
- 真实板 11 项数值逐位一致；`bom_cpl_guard` / `gen_flow_doc` / `release --apply` 正常，manifest 的 `uncovered` 正确写入 6 项。
- 顺带修：第 2 步拆分时误删的 `ROOT` 定义已补回（否则 `_load_uncovered` 无法定位 data）。

## [0.10] — 2026-12-11（架构第 2 步：拆分 check_package，零行为改动）

### 重构

- `check_package` **277 行 → 28 行**（只做编排），拆为 **1 个上下文 + 10 个检查函数**：

| 函数 | 职责 |
|---|---|
| `_Ctx` | 一次复核的共享上下文（files/process/parsed/meas/notes/items/层数推断） |
| `_check_layers` | 声明层数 vs 包内推断 |
| `_check_files` | 必需/应有文件、0 字节空文件 |
| `_parse_all` | 解析各层与钻孔、格式/单位一致性、铜层近空 |
| `_check_outline` | 板框闭合与外接尺寸（含圆弧离散点） |
| `_derive_measures` | 线宽/丝印线宽/孔径/槽宽/Via 子集 |
| `_check_copper_edge` | 铜到板边 |
| `_check_annular` | 孔环/过孔外径/孔边间隙/插件孔焊环 |
| `_check_mask_bridge` | 阻焊桥 |
| `_check_silk_to_pad` | 丝印到露铜焊盘 |
| `_collect_source` | 导出时间与 EDA 版本 |

- **依赖顺序显式写在 `check_package` 的 docstring 里**：`_parse_all` 必须先于其余（填充 `ctx.parsed`）；`_check_outline` 必须先于 `_check_annular`（后者用 `board_w` 校准 DRL 尺度）。
- 拆分手法：每段原样搬入函数，函数头做局部绑定（`parsed, meas, add = ctx.parsed, ctx.meas, ctx.add`），**函数体几乎不改**——把"改结构"的风险压到最低。

### 零行为改动验证

- 215/215 回归全过；结构 32/32。
- 真实板 11 项数值逐位一致（board 23.4577×23.4387 / edge 0.3142 / mask_bridge 0.0 / silk 0.0 / th_annular 0.2 / via_outer 0.61 / via_ring 0.305 / via_gap 0.4134 / track 0.178 / silk_width 0.127）。
- `bom_cpl_guard`、`release`（预览）、`gen_flow_doc` 全部正常。
- 静态检查（AST）确认各函数无未绑定名字（仅 `except ... as e` 与嵌套函数）。

## [0.9] — 2026-12-11（架构第 1 步：抽出解析层，零逻辑改动）

### 重构

- 新增 `scripts/gerber_parse.py`（391 行）：`read_package` / `parse_gerber` / `parse_drill` / `classify` / `outline_closed` / `decode` / `_arc_points` 及全部几何原语（`_pt_seg` / `_seg_seg` / `_flash_bbox` / `_bbox_gap` / `_pt_bbox` / `_seg_bbox` / `_flash_gap` / `_seg_flash_gap` / `_calib_scale` / `_PAD_MATCH_MM`）。**纯解析与几何，无判定、无输出、无工艺阈值。**
- `scripts/gerber_guard.py` **753 → 385 行**：只保留 `check_package`（检查编排）、`UNCOVERED`、`main`；通过显式 import 回导解析层名字，`gg.parse_gerber` / `gg.read_package` / `gg.Unsupported` 等旧调用方式全部保持可用。
- **解析层同时提供调试 CLI**（skill 内每个脚本都应是可直接运行的命令）：
  - `python gerber_parse.py <zip>` → 各层解析摘要（role/单位/格式/draws/flashes/regions/arcs/bbox）
  - `--json` → JSON；`--layer GTS` → 只看某层；`--full` → 输出完整 segments/flash_pts/hit_pts
  - 退出码：0 解析成功 / 2 读包失败或某层无法解析
- `tools/validate_skill.py` 恢复严格检查：**所有** `scripts/*.py` 都必须提供 `--help`（库模块也要有调试 CLI），当前 14/14 通过。

### 零逻辑改动验证

- 215/215 回归全过（结构 32/32、数据 0、privacy 0）。
- 真实板 11 项数值逐位一致：`board 23.4577×23.4387`、`edge 0.3142`、`mask_bridge 0.0`、`silk_to_pad 0.0`、`th_annular 0.2`、`via_outer 0.61`、`via_ring 0.305`、`via_gap 0.4134`、`track 0.178`、`silk_width 0.127`。
- `bom_cpl_guard`（依赖 `gg.read_package`/`check_package`/`Unsupported`）、`release --apply`（依赖 `gg.main`/`gg.UNCOVERED`）、`gen_flow_doc` 全部正常；manifest 的 `uncovered` 正确写入 6 项。

## [0.8] — 2026-12-11（全面复核：修复 3 个静默漏项）

### 修复：UNCOVERED 清单不完整（静默漏项）

- **问题**：规范库 29 条规则涉及 24 个 key，其中 `min_th_hole_gap`（插件孔孔边间隙）、`min_mask_expansion`（阻焊开窗扩展）、`min_npth_ring`（无铜孔焊环）三项**既未反推、也不在 UNCOVERED 清单里**。报告只显示 `NEEDS_EVIDENCE`，用户看"未评估项"清单时会漏掉，误以为只有 3 项没测。
- **修复**：`UNCOVERED` 由 3 项补为 **6 项**，每项标注原因与可补性（线距/焊盘距需网络识别、丝印字高需字符识别、插件孔间隙/阻焊扩展可由 DRL 与 GTS−GTL 补、无铜孔焊环需 EDA）。
- **守护**：新增回归 **GG19**——规则库每个 key 必须有归属（可反推 / process 声明 / UNCOVERED），否则测试失败。当前 24 = 15 可反推 + 3 process + 6 UNCOVERED，无遗漏。
- 测试 214 → **215**。

### 全面分析结论（见工作区 `ai-jlceda-分析报告.md`）

- 代码 3609 行 / 文档 1173 行 / 数据 ~95KB；零外部依赖。
- 能力：24 个规则 key 中 15 个可由 Gerber 反推、3 个由 process 声明、6 个明确不评估。
- 主要技术债：`gerber_guard.check_package` **276 行**（6 类几何检查塞在一处），建议拆分。
- 最大遗留风险：**未识别的 aperture 宏会静默变成 0 尺寸点**，导致漏报（比误报危险）；目前仅支持 C/R/O/Rect/RoundRect。
- 待补（按性价比）：`min_th_hole_gap`（同过孔逻辑，30 分钟）、`min_mask_expansion`（GTS−GTL，1 小时）。

## [0.7] — 2026-12-11（L3/L4/L5 验证：修复占位符原话可绕过门禁）

### 修复：占位符原话能通过门禁（红线漏洞）

- **问题**：`workflow.py confirm --user-reply` 只检查非空。`<用户原话>`、`TODO`、`...`、`用户原话`、`待确认`、`【用户回复】` 等占位符**全部能通过**并记为「用户确认」，直接违反红线 9（确认必须是用户原话、Agent 不得代填）。
- **修复**：新增 `_PLACEHOLDER_REPLY` 正则，拦截尖括号/方括号/圆括号包裹的模板、纯省略号、todo/tbd/fixme/placeholder/xxx、用户原话/用户确认/待填/待确认/待补充/占位/n-a；真实原话（含简短口语）不拦。
- 新增回归 W27（6 种占位符全部 BLOCKED）、W28（真实原话仍通过，不过度拦截）；测试 212 → **214**。

### L3/L4/L5 验证结果

- **L3 门禁**：init/未确认全 PENDING/确认记录原话+哈希/撤销回 PENDING 且连带失效/缺门禁封存 BLOCKED/全过封存成功（8 产物）/同版本拒绝覆盖/绑定文件改动→STALE/空原话拒绝 —— 全部通过。
- **L4 异常**：缺 `--process`、缺 `layers`、workflow.json 只读、`--bind` 越界、未知白名单任务、0 字节层文件 —— 全部正确阻断，无 traceback。
- **L5 一致性**：版本 0.6→0.7 三处一致、三家软链、HTML 内嵌 214、生成器键集断言、UNCOVERED 3 项 —— 全部通过。

## [0.6] — 2026-12-11（假阴性验证：修复 RoundRect/Rect 宏解析）

### 背景：L2 假阴性验证（构造已知缺陷看能否报出）

在真实板 Gerber 上做离线篡改，逐项验证「该报的能不能报」：

| 构造 | 结果 |
|---|---|
| 过孔焊盘 0.61→0.355（外径−孔径=0.05） | ✅ `PCB.VIA.RING_MIN` BLOCK |
| 板框整体缩 10%（含圆弧 I/J 同步缩放） | ✅ `PCB.EDGE.ROUTED` BLOCK（0.0） |
| 删除 GTS 层 | ✅ `GB.FILE.REQUIRED` BLOCK |
| 板框少一段（D01→D02） | ✅ `GB.OUTLINE.CLOSED` BLOCK |
| 声明 4 层但实际 2 层 | ✅ `GB.LAYERS.MATCH` BLOCK |
| 截断 zip | ✅ `Unsupported`，不 traceback |
| 阻焊桥过窄 / 丝印压焊盘 | 合成回归 GG04/GG13 已覆盖（真实板基线为 0，待人工核对） |

### 修复：RoundRect / Rect 宏解析（真实板暴露）

- **问题**：真实阻焊层 GTS 的 45 个开窗里 **27 个用 `RoundRect` 宏**、部分用 `Rect` 宏；解析器只认 `C/R/O`，这些被当成 **0 尺寸点**，阻焊桥与丝印到焊盘的计算失真。
- **修复**：
  - `Rect`（`宽X高X旋转角`）取前两参数为宽高；
  - `RoundRect`（`线宽X$2X$3X$4X$5`）按宏语义还原外接框：`2*max(|对角|) + 线宽`；
  - `_flash_bbox` 改为「只要有宽高就用矩形外接框」，不再按 shape 白名单。
- **修复后真实板**：`min_mask_bridge` 从 0.1499（仅算了 11 个圆形开窗）变为 **0.0**——暴露出圆角矩形焊盘与相邻圆开窗实际极近（中心距 1.256，半尺寸 0.69+0.55），属真实高密度布局，需人工核对（圆角矩形的外接框会低估约 0.05mm）。
- 新增回归 GG18（RoundRect 必须解析出尺寸），测试 211 → **212**。

## [0.5] — 2026-12-11（真实板端到端验证：修复圆弧与圆开窗两个误报）

### 真实板验证背景

在真实在线工程（嘉立创EDA 4.1.128，双层圆形板 23.5×23.4mm，BOM 23 行 / CPL 36 位号）上跑通 `health → drc_check → export_gerber → gerber_guard → export_bom_cpl → bom_cpl_guard`。**合成夹具掩盖的两个算法缺陷暴露**：

- **圆弧被当成直线（严重）**：`parse_gerber` 对 `G02/G03` 只记起点与终点，忽略弧线。该板板框由两段半径 11.75mm 的大圆弧构成，导致 `board_w` 算成 6.83mm（实际 23.46mm，**差 3.5 倍**）→ 铜到板边误报 BLOCK(0.0)、坐标极差会误报超框。
  - 修复：新增 `_arc_points()` 按 10° 离散圆弧并逐段记入 `segments`；板框尺寸改用 `segments` 端点（`points` 只记 D01 终点，会漏弧顶）。
  - 修复后：板框 23.458×23.439、`min_copper_to_edge` 0.0 → **0.3142**（PASS）。
- **圆形开窗用外接框近似（误报）**：斜向排列的圆形焊盘开窗，外接框相互重叠 → 阻焊桥算出 0（实际圆心距 1.25 − 半径和 1.1 = **0.15mm**，合格）。
  - 修复：新增 `_flash_gap()` / `_seg_flash_gap()`，圆-圆用圆心距减半径和、圆-矩用圆心到框减半径；矩形仍用外接框。

### 验证结论

- `drc_check`：0 错误（规则预设 `JLCPCB Capability(Two Layers Board)`）。
- `export_gerber`：15 个文件，文件名与合成夹具**完全一致**（说明夹具结构未编错）。
- `gerber_guard`（假设 2 层/1oz/1.6mm/绿油/HASL/锣边）：**12 PASS / 2 WARN / 0 BLOCK**。
  - WARN：丝印到焊盘 0.0（丝印压在焊盘开窗上，工厂会掏空，属**真实缺陷**）；插件孔焊环 0.2（≥0.18 极限，<0.25 建议）。
- `export_bom_cpl`：BOM 23 行 / CPL 36 行，位号集合一致；`bom_cpl_guard` 坐标极差 17.65×18.35 ≤ 板尺寸 23.46×23.44（**依赖板尺寸修复**）。
- 新增回归 GG16（圆弧离散）、GG17（斜向圆开窗精确间距），测试 209 → **211**。

## [0.4] — 2026-12-11（新增丝印到焊盘间隙检查）

### 新增能力

- **丝印到露铜焊盘间隙 `min_silk_to_pad`**（`gerber_guard`，纯 Gerber 几何）：丝印层（GTO/GBO）每条线段的**边缘**（中心线距离减去线宽一半）到阻焊开窗（GTS/GBS）外接框的最短距离；用外接框间距先粗筛再精确计算（线段-矩形几何），避免 O(n×m) 全量精算。
- 官方口径是“丝印到露铜焊盘”，不足不会报废但工厂会**自动掏空**该处丝印，可能丢失位号/极性标识，故按 WARN 提示；丝印与开窗重叠时 `min_silk_to_pad` 记 0 并额外提示。
- 解析扩展：`parse_gerber` 新增 `seg_w`（与 `segments` 一一对应的画线线宽），用于按边缘而非中心线计距。
- UNCOVERED 由 4 项降至 **3 项**（仅剩线距、焊盘距、丝印字高）。
- 新增回归 GG12–GG15（丝印远离 PASS / 压焊盘 WARN / 基线反推 / UNCOVERED 移除），测试 205 → **209**。
- 文档同步：gerber-export 能力表、SKILL/README/capabilities/pcb-rules/universal-workflow、gen_flow_doc 的“不评估”清单与 `GERBER_KEYS`。

## [0.3] — 2026-12-11（新增孔环/过孔几何检查）

### 新增能力

- **孔环与过孔几何**（`gerber_guard`，纯 Gerber + DRL）：
  - `min_via_outer`：过孔同心铜层焊盘的最小外径。
  - `min_via_outer_minus_drill`：过孔「外径 − 孔径」的最小值（官方硬限 ≥0.1mm）。
  - `min_via_hole_edge_gap`：过孔两两「中心距 − 半径和」的最小值（孔边到孔边，负值=孔重叠）。
  - `min_th_annular`：插件孔焊环单边 `(焊盘外径 − 孔径)/2`（仅新版有 `*_Via.DRL` 时反推）。
  - `parse_drill` 记录每个孔的坐标/孔径（`hit_pts`），并按 `*_Via.DRL` 区分过孔与插件孔；`_calib_scale` 用板框宽度校准 DRL 坐标尺度（mm/μm/小数位差异）。
- **关键防御**：无 `*_Via.DRL`（旧版导出）时 PTH 中过孔与插件孔混在一起，**不反推插件孔焊环**——否则会把 0.305 过孔误当插件孔、算出 0.15mm「焊环」而误报 BLOCK（旧版夹具 G20 曾因此挂掉）。
- UNCOVERED 由 5 项降至 **4 项**（仅剩线距、焊盘距、丝印字高、丝印到焊盘）。
- 新增回归 GG08–GG11（孔环够/不够、无 Via 文件不误报、基线反推），测试 201 → **205**。
- 文档同步：gerber-export 能力表、SKILL/README/capabilities/pcb-rules/pcb-placement/universal-workflow、gen_flow_doc 的「不评估」清单与 `GERBER_KEYS`。

## [0.2] — 2026-12-11（新增 Gerber 离线几何检查：阻焊桥 / 铜到板边）

### 新增能力

- **阻焊桥 `min_mask_bridge`**：从阻焊层（GTS/GBS）焊盘开窗外接框反推相邻焊盘最小间距（官方定义为“焊盘间距”≧0.10mm，故排除过孔 Via 开窗，避免过孔贴焊盘误报）。未声明 `mask_color` 时提示需补填（阈值随油墨颜色变）。
- **铜到板边 `min_copper_to_edge`**：铜层走线（线段-线段）与焊盘边缘（中心距离减外接半径）到板框线段的几何最短距离；`PCB.EDGE.ROUTED`(0.2) 与 `PCB.EDGE.VCUT`(0.4) 共用此测量、按声明的 edge 选规则。焊盘越出板框时距离为负，会触发 BLOCK。
- 这两项从 `UNCOVERED`（原标“需 EDA API 或几何运算”）移除——UNCOVERED 由 7 项降至 5 项。解析扩展：`parse_gerber` 记录 flash 位置/形状/矩形宽高与段名；新增纯离线几何函数（点-线段、线段-线段、外接框间距）。
- **修正夹具坐标 bug**：`make_fixtures.py` 顶层焊盘 `8+4i` 排到 x=68mm（板宽 60mm，焊盘在板外）；改为 `8+3i` 落入板内，重生成并更新 MANIFEST。这是新检查暴露的夹具缺陷，非检查误报。
- 文档同步：SKILL/README/capabilities/pcb-rules/pcb-placement/universal-workflow/gerber-export/gen_flow_doc 中“阻焊桥/铜到板边由 EDA DRC 负责、不重复实现”的旧表述，改为“已由 gerber_guard 反推（阻焊桥为近似）”。
- 新增回归 GG01–GG07（铜到板边够/不够、阻焊桥够/过窄、过孔开窗不误报、基线反推、UNCOVERED 移除），测试 194 → **201**。

## [0.1] — 2026-12-10（改名 ai-jlceda + 修复坏 zip 崩栈 + 版本号重设）

> 本版起版本号重设为 **0.1**（本 skill 自有编号体系）；更早的 0.11.x 条目为历史存档，仅作变更记录保留。

### 改名

- **skill 名改为 `ai-jlceda`**：目录、`SKILL.md` 的 `name`、README 标题与调用示例、`LICENSE`、`spec_drift.py` UA、`gen_flow_doc.py` 的 HTML 标题、`tests/run_tests.py` 的 V03 断言样例同步更新；三家工具（OpenCode/agy/Minimax）的软链改名为 `ai-jlceda` 并重指向。所有旧仓库地址与旧名均已移除，不保留任何上游引用。

### 健壮性修复（逐项审查）

- **写盘失败不再 traceback**：`workflow.py` 的 `confirm`/`init` 写 `workflow.json`、`drc_check.py` 的 `--json-out`、`export_gerber.py` 与 `export_bom_cpl.py` 的产物/清单写盘，在磁盘满 / 权限不足 / 只读盘时原本会抛 `PermissionError/OSError` traceback，现统一转 `BLOCKED(2)`。
- **封存半成品清理**：`release.py` 在写入 `<工程>/release/<版本>/` 中途失败会留下不完整封存包（易被误认为封存成功）；现 `_seal` + manifest/README 写入整体包 `try/except OSError`，失败即 `rmtree` 清理并报 `BLOCKED`。新增回归 RL19（父目录只读 → BLOCKED(2) 且无残留）。

### 代码修复

- **坏 Gerber zip 导致 traceback**（`scripts/gerber_guard.py`、`scripts/bom_cpl_guard.py`）：`bom_cpl_guard.board_from_gerber` 直接调用 `gerber_guard.read_package`，而 `zipfile.BadZipFile` 既不是 `bom_cpl_guard.Unsupported` 也不是 `OSError`，会绕过 `main` 的 `except (Unsupported, OSError)` 抛未捕获异常——用户传一个损坏/非 zip 的 Gerber 走 release 或 `bom_cpl_guard --gerber` 时程序崩溃而非 BLOCKED。修复：`read_package` 把 `BadZipFile` 转成 `gerber_guard.Unsupported`；`board_from_gerber` 把 `gg.Unsupported` 转译为本地 `Unsupported`（两个模块各自定义了同名不同类）。新增回归 **K37**。

### 口径刷新

- **实测版本**：本机 EDA 已升级至 **4.1.128**，内置 CLI 的 health/exec/save 在 4.1.128 实测通过；`README`（中英）、`data/known-pitfalls.json` EV-01、`cli_client.py` docstring 的"已验证 4.1.126"更新为"4.1.126 与 4.1.128"。

### 复验结果（2026-12-10）

- `python -B tests/run_tests.py` → **201/201 PASS**（新增 K37 坏 zip、RL19 封存写盘失败、GG01–GG07 Gerber 几何）
- `python tools/validate_skill.py .` → **32/32 PASS**
- 内置 CLI 通道在 EDA 4.1.128 实测：health（versionMatch:true）/ exec（ver=4.1.128）/ save（sch,pcb ok）均通过

## [0.11.3] — 2026-12-10（门禁撤销语义与封存加固）

### 代码修复

- **门禁撤销**（`scripts/workflow.py`）：每个门禁以**最近一条**记录为准——通过(1)之后再写入 2(修改后重审)/3(暂停) 会**撤销**此前的通过，该门禁回到 `PENDING`，其后全部门禁连带失效，**不得凭更早的通过记录封存**。`--bind` 只接受工程目录内的相对路径（拒绝绝对路径与 `..`）；`workflow.json` 非法时返回 `BLOCKED` 而不是 traceback；`run` 子命令不再改动工作目录。
- **封存加固**（`scripts/release.py`）：同一文件被重复指定 → BLOCKED；不同目录的同名文件（落盘会互相覆盖）→ BLOCKED；封存包内的复核报告会把本机绝对路径替换为包内相对名；`manifest.json` 新增 `recheck` 段，记录未加 `--strict` 与未覆盖项清单。
- **单层声明也要核对**（`scripts/gerber_guard.py`）：声明层数与包内推断层数不符即 BLOCK（此前 `layers=1` 完全不核对，且会按更宽松的单层限值判定）；zip 内同名不同目录条目 → BLOCKED。
- **BOM/坐标规范化闭环**（`scripts/bom_cpl_guard.py`）：`normalize` 会清洗坐标列表头单位，单位后缀剥离大小写不敏感（`1.5MM` 也剥），只剥 mm（其他单位原样保留，交给 check 报阻断）；BOM↔坐标跨文件位号比较不再区分大小写。
- **CLI 通道**（`scripts/cli_client.py`）：信封 `ok:true` 但无 `value` → BLOCKED（不再把 None 当空结果）；多行美化 JSON 也能解析；`discover()` 返回 health dict（无假 port、无顶层 `bridgeVersion`）；`health` 在 `versionMatch=false` 时告警。
- **DRC 不得把取数失败当零错误**（`scripts/drc_check.py`）：`pcb_Drc.check` 返回非数组时 BLOCKED。
- 三个连 EDA 脚本的 docstring 与 `--help` 文案已从"经 Bridge"改为"经内置 CLI"；`export_bom_cpl.py` 中途失败会清理半成品。

### 文档修正范围

- **P0 安装来源**（`README.md`）：原文让用户从旧版仓库安装（旧版仍带 `bridge_client.py`、依赖 easyeda-api Bridge，与"只走内置 CLI"冲突）。改为**从本 skill 自身分发**（本地目录 / 发布包），并新增**安装后自检**：`SKILL.md` 的 `metadata.version` 与 README 状态行一致、`scripts/cli_client.py` 存在、`scripts/bridge_client.py` 不存在。
- **P1 已验证版本口径**（`README.md` 中英两处）：原"已验证版本 EDA 4.1.93（在线端到端）"夸大了实测范围。改为：已验证 **4.1.126**（内置 CLI 的 health/exec/save 通道）、**4.1.93 与 3.2.149**（Gerber 解析，仅 2 层板），并明示 **DRC/Gerber 在线端到端未复测**——`docs/release-verification.md` 早已写明真实 EDA 端到端未完成，CHANGELOG 也只声称 CLI health 端到端。
- **P1 复核记录**（`docs/release-verification.md`）：`156/156 PASS` 与 2026-10-30 的日期改为本次实测项数与 **2026-12-10**，并新增"0.11.3 复验范围"（代码修复 / 文档修正 / 本次未做三段）。
- **P1 几何证据契约**（`references/geometry-evidence.md`）："必须保存 Bridge 只读回读"改为"必须保存**内置 CLI 只读回读**（`cli_client.py exec` 的 `value` 输出）、设计版本与测量日期"；"未打通所有 Bridge 字段提取"加注 **Bridge 通道已于 0.11.2 移除**。
- **P1 退出码语义**（`references/geometry-evidence.md` + `README.md` 术语表）：原文把退出码 `1` 写成 `BLOCKED`、与 README 冲突。改为"**退出码 1 = 硬冲突（硬阻断），2 = NEEDS_EVIDENCE（缺证据，不能下结论）**"，明确**不复用 BLOCKED 一词**（README 的 `BLOCKED`=退出码 2 指的是门禁/流程类脚本）；README 术语表补一条几何审计/原理图规格检查的退出码口径。
- **P1 触发用例**（`tests/trigger_cases.md`）：C01 输入正是"嘉立创EDA，启动！"却期望路由到 easyeda-api，括注"（建立 Bridge）"是去网关前的措辞。C01 期望改为"路由到 easyeda-api（其自身职责），本 skill 不得因'嘉立创EDA'字样抢先接管"；C02 删除"建立 Bridge"；新增 P13"在嘉立创EDA 里做板并导出 Gerber"覆盖 CLI-only 路径的正例；触发率基准由 10/12 改为 10/13。
- **P1 签名字典定位**（`references/api-map.md`、`references/units-and-ids.md`）：原把 `easyeda-api/references/classes/<类名>.md` 当权威签名字典，与 README"无需安装 easyeda-api"冲突。改为标注"**可选外部交叉核对**（如已安装 easyeda-api skill）"，并补"未安装时以本表与 `references/p0-findings.md` 的 2026-10-30 实测为准；不要猜签名"。
- **P2 规则流程**（`references/pcb-rules.md`）："官方三套预设自测全 PASS"补前提（声明的 `layers`/`copper_oz` 须与预设层别一致，否则出 WARN）；取当前规则的两步改为"先 `rules_check.py --dump-js > rules.js`，再 `cli_client.py exec rules.js --out rules.json`"。
- **P2 阈值来源标注**：在 `references/pcb-rules.md`、`references/library-selection.md`、`references/gerber-export.md`、`references/stage-approvals.md` 的人读阈值表旁加"**本表数值来自 `data/*.json`，人读表不得手改**"（改规范必须改数据文件并重跑 `spec_check.py --validate-data`）。
- **P2 分批尺寸统一**：`references/cli-runtime.md` 与 `references/universal-workflow.md` 的"导线 ≤15~20 / ≤15–20"统一为 **≤15**，与 `scripts/cli_client.py` 的 `n<=15` 一致（`data/known-pitfalls.json` BR-03 同步）。
- **P2 Bridge 表述**：`references/capabilities.md`、`references/schematic-layout.md`、`SKILL.md`、`README.md` 的"Bridge 自动采集未实现"类表述各加一句"**Bridge 通道已于 0.11.2 移除**"（历史事实陈述保留，不改写为"已实现"）。
- **P2 SKILL.md 快速调用表**：修掉错贴在几何测试行尾的孤立注释"缺陷注入与单元测试"，补 `schematic_spec_check.py` 与 `cli_client.py health` 两行。
- **P2 实测数字出处**（`references/p0-findings.md`、`references/gerber-export.md`）：注明公开的具体实测数字来自**开发期演示板（非用户设计）**，不能当作一般工程的预期值。
- **P2 CI 防漂移**（`.github/workflows/verify.yml`）：增加一步"重生成 `docs/workflow.html` 并与仓库内版本 diff，不一致即失败"（HTML 内嵌实时测试项数，易漂移）。
- **P2 版本一致**（`data/known-pitfalls.json` EV-01）："本机现为 4.1.93"更新为 **4.1.126（2026-12-10 迁移实测）**，evidence 同步。
- **README 结构**：新增 v0.11.3 小节；原 v0.11.0 / v0.10.0 小节在"它是什么"之前、顺序混乱，理顺为"它是什么 → 它能做什么 → v0.11.3 → v0.11.0 → v0.10.0 → 依赖与兼容"。
- **红线与流程同步**：`SKILL.md` 红线补一条"门禁以最近一条记录为准，通过后再记 2/3 即撤销，不得凭更早的通过封存"；`references/stage-approvals.md` 与 `references/universal-workflow.md` 同步该条，并写明封存新增的两类拒绝（重复指定、重名冲突）与报告路径脱敏。

### 复验结果（2026-12-10）

- `python -B tests/run_tests.py` → **192/192 PASS**
- `python tools/validate_skill.py .` → **32/32 PASS**
- `python tools/privacy_scan.py .` → **PASS（0 命中）**
- `python tools/make_fixtures.py --check` → **PASS**
- `python -B tests/test_geometry_audit.py` → PASS（28 项）
- `python -B tests/test_schematic_spec_check.py` → PASS
- `python scripts/spec_check.py --validate-data` → PASS
- `docs/workflow.html` 已用 `tools/gen_flow_doc.py` 重新生成并与仓库内版本一致
- **未复测**：真实 EDA 会话下的 DRC 与 Gerber 导出在线端到端（本环境无在线会话），故不声称已验证；已验证的只有内置 CLI 的 health/exec/save 通道（4.1.126）。

## [0.11.2] — 2026-12-10（彻底去网关）

- **本 skill 不再适用任何网关**：移除 `scripts/bridge_client.py` 与 `references/bridge-runtime.md`（原 easyeda-api Bridge 通道），删除三个脚本的 `JLCEDA_TRANSPORT` 后端选择器与回退逻辑——连 EDA **只走内置 CLI**（`cli_client.py`）。
- `cli_client.py` 去掉"兼容 bridge_client"的措辞与 `port` 参数，明确为唯一 EDA 通道；类名 `BridgeError` 保留（历史名，语义=通道错误）。
- 测试移除 bridge_client 的 B-* 断言（共 158 项，CLI 的 C-* 断言保留覆盖红线/防卡死/分批/环境清理/探测）。
- 文档全量改写为纯 CLI：SKILL.md description/compat/范围/红线、README 依赖表与安装/连接步骤、cli-runtime.md、capabilities、api-map、universal-workflow、pcb-rules、trigger_cases、release-verification。历史事实陈述（如"未实现 Bridge 自动采集"）保留。
- 验证：158 项回归 + 32 项结构校验 + CLI health 端到端全过。

## [0.11.1] — 2026-12-10（个人维护分支起点）

> 从本版起本 skill 由本人独立维护、持续更新，不再跟随任何上游。

- **通道改造**：连 EDA 的三个脚本（drc_check / export_gerber / export_bom_cpl）默认改走嘉立创EDA专业版**内置 CLI** 的 `invoke`，不再依赖 easyeda-api 的 Bridge / run-api-gateway 扩展 / Node.js。新增 `scripts/cli_client.py` 作为 bridge_client 的接口兼容层（execute/chunks/SAVE_SNIPPET/BridgeError/guard 一致，信封 ok/value ↔ success/result 映射），上层脚本逻辑零改动。
- 后端原可用 `JLCEDA_TRANSPORT=bridge` 回退（**已在 0.11.2 移除**）；CLI 路径用 `JLCEDA_CLI`、会话用 `JLCEDA_SESSION` 指定。cli_client 会清除宿主注入的 ELECTRON_RUN_AS_NODE / NODE_OPTIONS（实测否则 EDA 主程序被当成 node 运行）。
- 红线（下单接口拦截）与防卡死接口拦截在两个后端均生效。新增 `references/cli-runtime.md`，更新 SKILL.md / README / capabilities / bridge-runtime 的通道说明。
- 复查补强：cli_client 的红线/防卡死/分批/环境清理/探测报错纳入回归（新增 10 项断言，共 166 项全过），避免默认通道的保护逻辑无人测试；timeout 参数统一为秒、与 bridge_client 对齐；备份目录移出 skill；README/CHANGELOG 明确为个人维护分支。
- 验证：166 项离线回归 + 32 项结构校验全通过；CLI 通道实测 health/exec/save 与"非 PCB 文档 BLOCKED"路径正常（本机 EDA 4.1.126）。本分支自行维护，不依赖上游合入。

## [0.11.0] — 2026-11-04

- 仅增强原理图：新增项目规格模板及离线只读 schematic_spec_check.py，按稳定模块 ID 检查分区、标题/标签包含、模块边距、接口作用域、全量引脚状态与采集覆盖；支持嵌套模块、多点接口和多单元符号。
- 补充关键拓扑展示、按依赖分页、完整占位、未知引脚不得自动 NC、换料后重测文字及实际保存回读要求，不固定 ESP32 电路/坐标/页数。
- 将分区重叠、型号越框及通道覆盖缺口提炼为独立合成回归，接入原跨平台 CI。模板未填与缺通道/原生 ERC/目视记录不判通过。
- 保留原 156 项回归与 28 项几何测试，PCB、共享检查器/Bridge、制造导出及 G1–G5 逻辑未改。新工具不自动采集、不运行 ERC、不读图、不求解布局，不认证输入真实性或电路功能。

## [0.10.0] — 2026-11-02

- 基于用户提供的 ESP32 最小系统参考图，纳入拓扑优先、Stub 通道、功能分区、短而清晰的正交连线、独立标题栏的版式规范（不复制参考图电路或图片）。
- 加入 PCB 机械占位、USB-C 朝向、板载天线 Keepout、板框保护的规则；ESP32 特性按 Profile 条件启用，不误伤一般项目。
- 新增只读 geometry_audit.py、geometry-evidence 输入契约及 28 项独立合成测试。
- 保留 156 项原始回归和 G1–G5 门禁；原生 ERC/DRC、制造文件审查权威不变。未证实的布局评分、真实 3D、Bridge 自动取数不得宣称通过。
- 禁止默认清板；破坏性修改必须备份、用户授权与回读对账。
## [0.9.0] — 2026-10-30

首个可分享版本（beta）。

### 范围
需求 → 原理图 → PCB → 导出 **Gerber + BOM + 坐标** → 封存。不含下单、上传、CAM/DFM 外部复核、样机与 ECO。

### 包含
- 规范库 `data/`：PCB 制板工艺 29 条、SMT 设计规则 20 条（声明贴片才启用）、BOM/坐标 24 条；每条带来源、抓取日期与官方原文片段；三档判定（limit / recommended / cost_trigger）。
- 脚本（仅 Python 标准库）：`bridge_client` `drc_check` `export_gerber` `gerber_guard` `spec_check` `rules_check` `bom_cpl_guard` `export_bom_cpl` `workflow` `release` `spec_drift`。
- 流程：G1–G5 对话确认门禁（必须带用户原话、按序、绑定文件哈希、文件变化自动失效）；封存前当场重新复核。
- 红线：永不调用下单类接口；已知会卡死 EDA 的导出接口默认拦截；缺工艺声明一律 BLOCKED，不猜工艺。
- 测试：缺陷注入 + 单元共 156 项（离线），全部使用**合成夹具**（`tools/make_fixtures.py` 生成，字节级可复现）。

### 已知限制
- 触发用例（`tests/trigger_cases.md`，22 条）**尚未在真实会话中实测**。
- 在线端到端（`--live`）仅在 EDA 4.1.93 上验证；Gerber 解析在 3.2.149 与 4.1.93 的导出上验证过，且只验证过 **2 层板**，内层/内电层解析未经真实多层文件验证。
- 规范数据取自国内站（jlc.com），国际站（jlcpcb.com）数值不同且未提供。
- 运行时输出为中文；英文只有本 README 与术语对照。
- 无法验证 C 编号与器件是否对应、极性/旋转是否正确；几何类检查（线距/焊盘距/阻焊桥/孔环/板边）交给 EDA 自身 DRC。
- `jlc-pcb.com` 站点对程序化访问返回 403，`spec_drift` 对它无法比对，需人工抽查。

### 规范符合性
- 对照公开的 Agent Skills 规范（agentskills.io/specification）逐条自检：`python tools/validate_skill.py`（32 项）；回归测试 V01–V06 同时验证校验器本身能抓到典型违规。
- 修复了发布前自检发现的两个真实问题：frontmatter 的 `metadata:` 行里混入了字面量 `/n`（会使 YAML 无法解析）；全包文本文件使用 CRLF 换行（已统一为 LF）。
- `description` 补充了“当用户…时使用”场景句与常用说法（打样、生产文件、制造文件、钻孔、阻焊、贴片文件）。

### 隐私
- 发布前已移除所有真实设计数据；回归测试 `B08` 会扫描整个包，发现个人/本机/项目标识即失败。

### 公开发布复核（2026-10-30）
- 移除公开测试脚本中旧有个人/工程标识的拼接字符串，改为通用隐私特征扫描（包括嵌套 ZIP 与 UTF-16 CSV）。
- 合成 Gerber 测试 ZIP 改为无压缩、固定元数据，确保不同 zlib 版本生成的夹具可以逐字节复现。
- 测试阻止产生 Python 字节码缓存，避免其干扰结构与分发检查。
- 补充跨平台离线 CI、安装指南、Bridge 分层依赖说明、忽略本地项目和私密文件的规则。
- 修正生成的流程 HTML 里误称“随仓库提供真实设计文件”的旧描述。
