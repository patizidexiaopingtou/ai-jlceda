# 统一工程流程与门禁闭环 · R1

全生命周期覆盖：**需求与安全定界 → 方案计算 → 原理图设计与评审 → 库/封装锁定 → PCB 规则/布局/布线与后布线审计 → 导出 Gerber + BOM + 坐标与本地封存 → 首版 Bring-Up 与 ECO 改版**。不含：自动下单、外部上传、实机仪器操作与官方安规/EMC 认证。

> **三档任务分级（避免过度门禁）**：
> - **L0 局部编辑/单点计算**（改阻值、补下拉、改几根线、单项公式计算）：直接操作 + 局部回读/增量 ERC 或 DRC，**不建** `chips.json`/`placement-rules.json`/`power-widths.json`，**不走** `workflow.py confirm`。
> - **L1 单阶段评审/局部改板**（审一张原理图 PDF、审布局/布线质量）：直达对应入口，采用“假设先行 + 显式前提”出结论；仅实际存在对应敏感/大电流电路且进入下阶段时才按需产出交接物。
> - **L2 完整制板与封存放行**：严格执行下表 G1–G5 门禁顺序与 `workflow.py` / `release.py --apply`。
>
> **增量复核与统一快照原则**：已验收未改动部分禁止重做；中间迭代传 `--baseline`（零新增阻断即退 `0` 并提示历史遗留，且 `--json-out` 始终写完整全板报告不污染基线）；G3/G4 批量收口先用 `pcb_routing_guard.py snapshot-board --out board.json` 一次拉取全板，所有守卫离线复用同一快照，仅在最终 G4/G5 放行前跑全量清零。

## 七组工程阶段 → 节点 → 门禁（附可机读交接物）

| 组 | 节点 | 核心动作（★必做 / ○按需可选） | 门禁与交接物 |
|---|---|---|---|
| 工程保护 | E1 | 确认高风险安全域升级；记录基线计数；约定写操作 5 步事务（查 `doc` → 快照 → 预览分批 → barrier/`save` → 回读） | — |
| 需求架构 | A1 需求量化 | 五问工况 + 量化指标与功率预算；用 `hw_calc.py` 算线宽/热耗/电感/分压/TVS 钳位链，禁止心算 | — |
| | A2 工艺声明 | **用户填写** `process.json`：`layers` / `copper_oz` 必填（绝不猜），其余字段缺失标 `NEEDS_EVIDENCE` | — |
| 原理图 | S1 选型 | 完整 MPN / 封装后缀 / 立创 C 编号对照原厂 datasheet，按 `chip-characteristics.md` 查 10 维芯片固有特性（见 `library-selection.md`）；换料跑 `chip_guard.py compare-sub` | — |
| | S2 绘制 | 功能分区先行（左→右信号、上→下电源、电源朝上/地朝下、零四线十字结），优先 `SCH_Source*` 分批落图（器件 ≤12、导线 ≤15）、等 barrier、save 与回读 | — |
| | S3 评审 | ★ 五问工况 + 兄弟板比对 + 七大领域与 10 维芯片特性评审 + `schematic_aesthetics_guard.py` 版面整洁度体检 + 三参 `sch_Drc.check`；○ 含敏感/多 IC 量产板建 `chips.json` 跑 `chip_guard.py check` 与 `export-placement` | **G1 原理图**（产出 `placement-rules.json` + `power-widths.json`） |
| | S4 入板锁定 | 逐颗核对核心器件的符号引脚、封装焊盘、EPAD 网络、MPN 后缀及与 `process.json` 工艺兼容性，确认后才允许 `importChanges` 进 PCB | **G2 库/封装**（入板锁定门） |
| PCB | P1 规则 | 叠层规划 + 加载对应层数预设 → 建网络类/差分 → 写回；★ **`rules_check.py` 必须在布局布线前先定尺子** | — |
| | P2 布局 | ★ `pcb_routing_guard.py snapshot` 冻结机械孔白名单；全包络实测 BBox 分区布局；落地热/EMC/敏感隔离；★ 跑 `check-placement --rules placement-rules.json` | **G3 布局** |
| | P3 布线 | 关键回路/高速/功率优先、强制 45° 折角/圆弧（零锐角 `<80°`、零 90° 直角）、铺铜缝合与丝印收尾；save → 重载 | — |
| | P4 评审 | ★ `snapshot-board --out board.json` 一次拉取后离线复用跑 `verify-holes` + `check-routing` + `check-power-widths` + `render-svg` 视觉预览，再跑 `drc_check.py` 严格清零 | **G4 PCB** |
| 制造 | M1 导出 | `export_gerber.py`、`export_bom_cpl.py`（均只读，拒绝覆盖已有文件） | — |
| | M2 复核 | `gerber_guard.py`（离线反推阻焊桥/板边/孔环/丝印）、`bom_cpl_guard.py check` | **G5 导出放行** |
| 封存 | M3 封存 | `release.py --apply`：当场重新复核 + 校验 G1–G5 有效且哈希未变 + 本地写哈希清单 | 本地发布包 |
| 回板 | L1 调试/ECO | 冷态查短 → 限流分级上电 → 实测回溯 `hw_calc.py` → 四要素 ECO 同步回写原理图/PCB/BOM 与版本号（见 `bringup-and-eco.md`） | — |

## 门禁机制（`workflow.py`，dialogue 模式）

- `confirm` 必须带 `--user-reply`（用户原话，拒绝占位符）；通过(1)必须 `--bind` 工程目录内相对路径文件并记录 sha256（拒绝绝对路径与 `..`）。
- **严格按序**：前序门禁不是 `CONFIRMED`，后序不得确认；被绑定文件任一改动即触发该门禁及后续全部门禁变 `STALE`。
- **最近一条记录为准**：通过(1)之后再写入 2(修改后重审)/3(暂停) 会**撤销**此前通过，回到 `PENDING` 且后续门禁连带失效。
- `release.py` 封存前强制：G1–G5 全 `CONFIRMED`、Gerber/BOM/坐标全被 G5 绑定且哈希未变、拒绝重复指定或异目录同名文件、当场重跑复核、报告剥离本机绝对路径、`manifest.json` 如实记录未覆盖项。

## 失败回退路径

需求/工况错 → A1；电路/参数/连接错 → S2/S3（并同步更新 `placement-rules.json`/`power-widths.json`）；封装/引脚/MPN 错 → S1/S4；规则过松 → P1；机械孔/布局/锐角直角/电源线宽/DRC 错 → P2/P3；Gerber/BOM 复核阻断 → P3/P4 修改后**重新导出并重新确认**（不覆盖旧包，旧确认自动失效）；回板故障 → L1 记录 ECO 回写并升版本号。
