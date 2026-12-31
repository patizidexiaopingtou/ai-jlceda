# 嘉立创 DFM 客户端使用说明与一键自动化指南

> **DFM 执行者约定**　先按 《主副协同规范》 分派。下文所有 DFM 命令均由已指定的副模型执行。主模型只验收证据，超时不接管。用户明确另有安排时按其要求执行。

> **给 AI 的傻瓜式执行规则**：不要手写鼠标点击脚本、不要猜窗口坐标、**不要点工具栏的「导出报告(R)」**（该内置网页 PDF 导出器经常卡在“正在导出PDF”）。PCB 检查与数据导出由指定执行者运行下方一条命令即可全自动完成「导出 Gerber → 导入 DFM → 执行 PCB 检查 → `Alt+F → E → D` 导出 `dfm.zip` → 解析结果」。

## 目录

1. [一条命令直接跑（PCB DFM 全自动）](#1-一条命令直接跑pcb-dfm-全自动)
2. [官方客户端安装、登录与界面要点](#2-官方客户端安装登录与界面要点)
3. [PCB 检查与 SMT 检查操作流程](#3-pcb-检查与-smt-检查操作流程)
4. [看懂检查结果、字段含义与官方误报原则](#4-看懂检查结果字段含义与官方误报原则)
5. [DFM 合法工程豁免清单（严禁为“清零告警”破坏正常设计）](#5-dfm-合法工程豁免清单严禁为清零告警破坏正常设计)
6. [画完板后的复检分工（清理与 DFM 冲突项）](#6-画完板后的复检分工清理与-dfm-冲突项)

---

## 1. 一条命令直接跑（PCB DFM 全自动）

```bash
# 方式 A：直接从当前嘉立创 EDA 导出 Gerber 并送入嘉立创 DFM 检测 + 导出解析
python $S/scripts/jlc_dfm_check.py run --from-eda --out-dir <工程目录/dfm-check> --json-out <工程目录/dfm-check/dfm_summary.json>

# 方式 B：已有 Gerber zip，直接送入嘉立创 DFM 检测 + 导出解析
python $S/scripts/jlc_dfm_check.py run --gerber <gerber.zip> --out-dir <工程目录/dfm-check> --json-out <工程目录/dfm-check/dfm_summary.json>

# 方式 C：跨平台离线解析已导出的 dfm.zip（或 dfm.json）
python $S/scripts/jlc_dfm_check.py parse <dfm.zip> --json-out dfm_summary.json

# 方式 D：按类别展开全部告警点（一步拿齐 EDA 精确坐标、同层命中 track_id 与自动诊断，严禁手写脚本解压 dfm.zip 或解析 Gerber）
python $S/scripts/jlc_dfm_check.py inspect <dfm.zip> --board-json board.json --category line_stub,line2line_same --severity ALL --json-out dfm_inspect.json
```

**前置条件**：
1. Windows 桌面环境，已打开或安装嘉立创 DFM 客户端（脚本自动探测运行中的 `dfmapp_submodule`，未运行时自动启动 `JLC_DFM_EXE` 或常见目录的 `dfmapp.exe`）。
2. **输入法避坑（关键）**：中文输入法激活时会截获 `Alt+F → E → D` / `Alt+F → O` 等菜单字母加速键导致导出失败。`jlc_dfm_check.py` 已内置 Win32 `EnsureEnglishIme`（发送 `WM_IME_CONTROL(IMC_SETOPENSTATUS=0)` 关闭中文 IME + `WM_INPUTLANGCHANGEREQUEST(00000409)` 切英文半角）并优先走 UIA 实点 `文件(F)`；若使用强拦截的第三方中文输入法仍偶发失效，请先按 `Shift` / `Win+Space` 切为英文半角输入法，或手动点击 `文件(F) → 导出(E) → 导出DFM数据(D)`。
3. 若使用 `--from-eda`，嘉立创 EDA 当前激活页签必须是目标 **PCB** 页面。
4. 退出码：`0`=核心制造项无红项，`1`=有核心制造红项（BLOCK），`2`=环境/客户端阻断（BLOCKED）。

## 2. 官方客户端安装、登录与界面要点

- **系统与安装**：嘉立创 DFM（`https://jlc-dfm.com`）目前仅支持 Windows 桌面端；默认一键安装即可。
- **登录要求差异（重要）**：
  - **打开 Gerber 文件/目录/压缩包 + 执行 PCB 检查**：**无需登录**，可离线本地运行。
  - **打开 PCB 原文件（AD / Protel / PADS）** 或 **执行 SMT 检查**：**需要联网并登录嘉立创账号**。
- **主界面六大区域**：
  - 标题栏（可在 嘉立创DFM / 嘉立创下单平台 / 嘉立创EDA专业版 间切换）；
  - 菜单栏（`文件(F)`、`编辑(E)`、`视图(V)`、`操作`、`工具`、`选项`、`帮助`）与工具栏；
  - 左侧面板：顶部三大按钮（`3D仿真图预览`、`执行PCB检查`、`执行SMT检查`）+ 三个选项卡（`概述`、`PCB结果`、`SMT结果`）；
  - 中间渲染区：2D PCB 视图（滚轮缩放、中键拖动、点击分析项记录自动高亮定位）；
  - 右侧面板：层列表（含影响标志、显示开关、工作层红框、捕捉层；右键层名可做层排序/钻孔格式调整）+ 价格交期预估与一键下单（本 skill 永不自动下单）；
  - 底层状态栏：选中数、捕捉模式（端点/中点/交点/弧中心/轮廓/骨架/Profile）、单位（`mm`/`mil`）。
- **常用快捷键（须处于英文半角输入法，避免中文 IME 截获字母加速键）**：
  - `Alt+F → E → D`（或鼠标点 `文件(F) → 导出(E) → 导出DFM数据(D)`）：**导出 DFM 数据**（产出 `dfm.zip` / `web.zip` / `all_color_simulation_image.zip`，最稳妥的机读导出方式）；
  - `F`：在 实心 / 轮廓 / 骨架 视图间切换（查短槽、碎线填充时很有用）；
  - `Ctrl+N`：查看负性；`Home`：全图显示；`E`：区域视图；`M`：测量；`Q`/`W`/`T`：点选/框选/单层网选。

## 3. PCB 检查与 SMT 检查操作流程

1. **PCB 裸板检查（可全自动）**：
   - 导入 Gerber（`文件 → 打开` 或拖拽）→ 点击 `执行PCB检查` → 等待全量分析弹窗结束 → 查看 `概述`（层数、板厚、尺寸、最小线宽/线距/孔径/孔环、孔数、锣程、沉金面积）与 `PCB结果`（线路、阻焊、丝印、钻孔四大模块）→ 通过 `Alt+F → E → D` 导出 `dfm.zip`。
   - 需要自定义工厂工艺门槛时，可在 `选项 → 规则设置` 新建自定义规则集覆盖默认阈值。
2. **SMT 贴片装配检查（需联网登录）**：
   - 点击左侧 `执行SMT检查`，打开独立 SMT 2D/3D 仿真分析界面；
   - 若导入的是 **Gerber**（而非含元件信息的 EDA 原文件），必须先点 **`BOM匹配`** 加载并匹配 BOM/坐标元件（流程与嘉立创 SMT 下单页一致；未自动匹配项需人工补全）；
   - 完成后点击 **`保存并关闭`**，匹配好的元件会自动同步回主界面，随后查看 `SMT结果` 的元件间距、碰撞、焊脚与焊盘吻合度、插件孔对齐等 18 项检测结果。

## 4. 看懂检查结果、字段含义与官方误报原则

- **四色等级**：`红色`=危险（不达标，需修改）；`黄色/橙色`=警告（临界，建议关注）；`绿色`=安全；`灰色`=无相关结果（无问题或不涉及）。
- **分析项结果通用字段**：`对象1` / `对象2`（如 `r10`=直径 10mil 圆、`rect10x20`=矩形、`oval10x20`=长圆、多边形——非大铜皮的多边形对 DFM 分析不友好）、`层` / `关联层`、`报警值`（三级阈值）、`实际值`、`坐标`。
- **官方明确说明的误报原则**：DFM 按几何规则机械测量，结果**测量本身准确，但有效性可能存在误报**（例如 `pth_ar` 把过孔误识别为插件孔导致大量红项、`tht2smd` 把螺丝孔误识别为插件孔、阻焊 `coverage` 把同网走线误报为开窗露线）。各模块逐项误报边界见 PCB 检测项与 SMT 检测项参考文档。

## 5. DFM 合法工程豁免清单（严禁为“清零告警”破坏正常设计）

**核心铁律**：DFM 只做几何规则扫描，**不理解电路意图、散热需求、射频结构与外壳装配**。以下提示在 PCB 工程中常常是**故意且必须这么做的设计**，必须先核设计意图，**绝不允许为了“把告警数清零”而盲目删孔、删焊盘或缩回接口**：

| DFM 提示项 | 常见合法工程场景（不应盲改） | 正确处理方式 |
|---|---|---|
| `via_stub`（无连接过孔） | GND 缝合地孔/屏蔽围栏、QFN/功率器件 EPAD 散热过孔、测试/定位孔、单面走线端点孔 | 仅删 100% 确认废弃且未锁定的孤孔；其余保留并登记豁免 |
| `hole_on_pad` / `via2pad` | **仅限**大面积 QFN/DFN/模块中心散热焊盘（EPAD，`≥ 80×60 mil`）过孔阵，或明确下单树脂塞孔盘中孔工艺的设计 | **2/4 层常规过孔盖油板严禁在 0402/0603 或细脚普通贴片焊盘上打盘中孔**（回流吸锡必发立碑/虚焊/打烂细脚）；用 `jlc_dfm_check.py inspect --category hole_on_pad` 自动拆分 `EPAD_THERMAL_VIA`（保留豁免）与 `FINE_PITCH_PAD_PIERCED`/`NORMAL_SMD_VIA_IN_PAD`（拉出焊盘外侧扇出） |
| `pad2edge` / `comp_x_edge` | USB-C/RJ45/卡座/侧插接插件、邮票孔或故意贴边搭焊焊盘 | 保留机械位置，严禁为消告警缩进板内导致无法装壳 |
| `line_stub`（裸线头） | 射频开路调谐短截线（Open Stub）、板载天线辐射臂、刻意预留的飞线/测试支路 | 先查所属网络，确认非 RF/测试用途的真残线才删 |
| `neg_pad_ar` / `miss_pth` | 阻焊定义焊盘（SMD 绿油限位防连锡）、双面同位光学 Mark 点或测试盘 | 核实封装设计意图后保留，严禁乱补孔 |
| `pth_ar` / `coverage` / `tht2smd` / `via_2_pth` | 过孔误判为插件孔、同网出线过开窗、螺丝孔或非波峰焊治具、非树脂塞孔工艺 | 确认属上述情形后直接登记豁免 |
| `line2line_same`（一侧 `r8` 且该层同网覆铜） | 嘉立创 EDA 导出覆铜轮廓默认使用 `0.2mm (8mil)` 描边，同网走线贴近覆铜边界时被误判为双走线间距不足 | `inspect` 自动标为 `POUR_OUTLINE_FP`，直接跳过/豁免，严禁手工解析 Gerber |

- **留痕豁免用法**：可将已核实的合法豁免写入工程内 `dfm-waivers.json`（格式 `{"waivers":[{"category":"via_stub","reason":"GND缝合与EPAD散热孔"}]}`），传给 `jlc_dfm_check.py run/parse --waivers dfm-waivers.json` 自动标记为 `【工程豁免】` 并保留审计记录。
- **给轻量模型的防过度分析守则**：
  1. **禁止手写脚本解压 `dfm.zip` 或解析 Gerber 原文**：一律先运行 `jlc_dfm_check.py inspect <dfm.zip> --board-json board.json --category <类别>` 一步获取全量 EDA 坐标、命中 `track_id` 与自动诊断。
  2. **按改动复杂度严格分批**：纯删除/截短类（如 `line_stub`）单批 10~15 处；**改线/避让/移孔类（如 `line2line_same`、`hole_on_pad`、`pth2line`）单批严控 2~3 处**（防止逐处几何寻优拉爆长会话上下文触发超时/断连）。对 `POUR_OUTLINE_FP` / `RF_OR_TEST_SUSPECT` 或 3 轮内无法确认成因的单点直接跳过登记。
  3. **既有泪滴防撞**：`board.json` 快照不含既有 `TearDrop` 轮廓，改线后以 `drc_check.py` 实测为准；若遇 `TearDrop to Track` 仅差 `0.5~1 mil`，优先微调分支线宽或微抬折点 `0.3~0.5 mil` 一步清零。
  4. **盘中孔移出优先看 `inspect` 的【就近可移】/【微移可救】/【局部夹死】标签**：`inspect --category hole_on_pad,via2pad` 会自动快筛 45/85 mil 内顶/底层全避让**且同层无跨异网线墙（拓扑直达）**的落脚坐标，并在第 3 阶段自动试探 `4mil` 起小步沿线滑移 + 缩环至 `12/20mil`（强制过孔外铜环距同网焊盘 `≥4.5mil`，防反生新的 `pad2pad <4mil` 红项）；标为 `【局部夹死】` 的默认跳过（禁止自己手写暴力网格搜索脚本）；若实操中发现某颗过孔仍会跨越异网走线或必须改动无关网络，**严禁私自改道异网走线或陷入长链排查**——默认跳过并在汇报中说明，若属必须修复的真红项且唯一方案是局部微调相邻网络，则先向用户发起一次定向授权，获批后再执行；移孔新连线必须满足**首段沿焊盘中心轴向直出（轴向受阻改垂直直出）+ 0°/45°/90° 钝角折线**，同时注意移走原贴盘大过孔后勿遗漏焊盘实铜连线，并每批立刻过 `rebuildAllCopperRegions()` + `drc_check.py`（捕获 `Fill Region` 擦碰与断连）及 `check-routing`。
  5. **阻焊桥（`bridge`）与开窗露线（`coverage`）一键诊断及 `-3937` 避坑**：直接运行 `jlc_dfm_check.py inspect <dfm.zip> --board-json board.json --category bridge,coverage --severity RED`，工具自动按顶/底层阻焊文件（`.GTS`/`.GBS`）匹配同层焊盘与走线，区分 `DIFF_NET_BRIDGE_HIGH_RISK`（异网 `<3.5mil` 连锡高危，核实铜距 `≥6mil` 后单边阻焊扩展下调 `2.0→1.0mil`）、`FINE_PITCH_SOLDER_BRIDGE`（0.4mm 密脚封装下调 `2.0→1.5mil`）与 `SAME_NET_COVERAGE_FP`（同网出线误报）/`DIFF_NET_EXPOSED_TRACK`（异网真露线高危）；**调 `pcb_PrimitivePad.modify` 改阻焊扩展时必须传嵌套键 `{ solderMaskAndPasteMaskExpansion: { topSolderMask, bottomSolderMask } }`（严禁扁平传键，且严禁回传值为 `-3937` 的 `topPasteMask`/`bottomPasteMask` 哨兵字段，会静默不生效，见 `PC-22`）**并 `get` 回读验真；因 DFM 单类存在采样截断，首轮修完复检后须再次核查是否露出下一批接近 `4.0mil` 的细脚封装。
  6. **批量消除 `lines`（`4.0mil` 线宽）红项与系统盘预检**：批量提宽 `4.0mil` 细线至 `4.5~5.0mil` 时，离线预检须按双侧同时加宽与目标门限（线/盘 vs 过孔/铜区）核算；若触发少量原生 DRC 间距错，须按 `(net, layer, drc.x*10, drc.y*10)` 坐标匹配实时线段（勿用 DRC 临时展示号，见 `PC-23`）阶梯回调至 `4.15~4.4mil`（严格 `>4.0mil` 即可脱离 DFM 红线）并扫描 `w<=4.05mil` 归零；若 `pcb_Drc.check` 无异常却返回 `undefined`，先核查系统盘是否已满（至少留 `1~2 GB`，见 `BR-08`），必要时将 `--out-dir` 指向空闲数据盘。

## 6. 画完板后的复检分工（清理与 DFM 冲突项）

当 Windows 本机可用嘉立创 DFM 客户端时，**制造几何类问题一律以嘉立创 DFM 为唯一权威，跳过会与 DFM 打架的离线近似复检**：

| 检查维度 | 唯一权威 | 原 skill 旧检查处理方式 |
|---|---|---|
| 线宽、走线间距、同网间距、线距铜皮、盘到线、焊盘距焊盘、盘到铜皮 | **嘉立创 DFM** | 不再依赖 `gerber_guard.py` 几何反推 |
| 焊盘孔环、PTH 孔到线、VIA 到焊盘、孔落焊盘、无连接过孔、槽宽 | **嘉立创 DFM** | 不再依赖 `gerber_guard.py` 几何反推 |
| 阻焊桥、开窗露线、焊盘负开窗、碎线填充 | **嘉立创 DFM** | 不再依赖 `gerber_guard.py` 外接框近似 |
| 丝印距焊盘、丝印距孔、丝印线宽 | **嘉立创 DFM** | `audit-all` 传 `--with-jlc-dfm` 跳过冲突的 `check-silkscreen` |
| 贴片装配（元件间距/碰撞/焊脚吻合度/插件孔对齐与尺寸） | **嘉立创 DFM（SMT检查）** | 与 `bom_cpl_guard.py`（CSV 格式/DNP/位号对账）互补 |
| 文件包完整性（缺层/空文件/M02/板框闭合） | `gerber_guard.py --structure-only` | 仅做包完整性快检；仅无 DFM 环境降级跑全量 `gerber_guard.py` |
| 原理图↔PCB 同步、飞线/网表连通、EDA 原生 DRC | `sch_pcb_sync_guard.py` + `drc_check.py` | **必须保留**（DFM 看不到网表与原理图） |
| 机械孔冻结、旧板冻结区、器件本体重叠、布局距离、差分对等长、电源线宽语义、回流地孔/割地 | `pcb_routing_guard.py audit-all --with-jlc-dfm` / `verify-frozen` | **必须保留**（DFM 看不到电气/结构语义） |
