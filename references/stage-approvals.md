# 阶段确认（dialogue 模式）

本 skill 仅实现 `dialogue`（维护者 2026-10-30 决定）。`formal_engineering`（工程师本人填审批 JSON + packet_sha256 绑定）暂不做（设计上可扩展：由工程师本人填写审批 JSON，并以 packet_sha256 绑定当前版本）。

> **适用范围**：本阶段确认与 `workflow.py` 仅在 **L2 完整制板与本地封存放行**时启用；**L0 局部编辑/单点计算** 与 **L1 单阶段评审** 无需跑 G1–G5 确认仪式。

## 规则

- 每个门禁（G1–G5）由 Agent 汇报：**本次实际产出、未解决问题、风险、下一阶段依赖**，然后等用户**编号答复**。
- 用户在对话里确认 = 记录“用户已确认”，**不生成电子签名，也不当作技术通过**；专项检查（DRC、gerber_guard 等）照常执行。
- Agent 不得自动代答、不得把“继续”当作批准未呈现的风险。
- 修改后失效：确认只对当时呈现的版本有效，变更后须重新确认。
- **每个门禁以最近一条记录为准**：通过(1)之后再写入 2(修改后重审)/3(暂停) 会**撤销**此前的通过，该门禁回到 `PENDING`，其后全部门禁连带失效——**不得凭更早的通过记录封存**。用户改了主意就是改了主意，旧记录不再作数。
- `workflow.py confirm --bind` 只接受**工程目录内的相对路径**（拒绝绝对路径与 `..`）。

## 封存（release.py）的一致性要求

- 封存前当场重新复核（不信旧报告），并要求 G1–G5 全 `CONFIRMED`、Gerber/BOM/坐标都被 G5 绑定且哈希未变。
- **同一文件被重复指定 → 拒绝**（`--gerber/--bom/--cpl/--extra` 不能指向同一个文件）。
- **不同目录的同名文件 → 拒绝**（落盘按文件名扁平化，会互相覆盖，导致封存的不是复核过的那一版）。
- 封存包内的**复核报告会把本机绝对路径替换为包内相对名**（工程目录替换为 `<工程目录>`），不外泄本机路径。
- `manifest.json` 新增 `recheck` 段：记录**未加 `--strict`**（即局部模式）以及**未覆盖项清单**（本 skill 不评估、由 EDA 自身 DRC 负责的项），不得被当作通过。

## 格式

```
【G3 布局确认】本次产出：模块分区图、间距报告、3 项例外
未解决：① 模组天线净空 12mm（项目目标 15mm）② U3 距板边 0.35mm（锣边 ≥0.2 满足；若用 V 割需 ≥0.4）
请回复：[1] 通过并进入布线  [2] 修改后重审（请写明改动）  [3] 暂停
```

> 示例中的限值来自 `data/*.json`，人读表不得手改；改动规范必须改数据文件后重跑 `scripts/spec_check.py --validate-data`。

## 各门禁的最低汇报内容

| 门禁 | 必须呈现 |
|---|---|
| G1 原理图 | 假定/实测工况结论、兄弟板比对（若有）、整板电源树与电气降额/保护链/复位安全评审结论、`schematic_aesthetics_guard` 版面体检与独立 eval 三参 ERC 结果、未连接引脚清单；**存在敏感/大电流电路且进入 PCB 阶段时**产出跨阶段约束表及机读 `placement-rules.json` / `power-widths.json`（均须基于实算值并移除 `_example_only`） |
| G2 库/封装 | 核心器件完整 MPN/封装后缀与引脚对照 datasheet 结论、EPAD 电气网络、与 `process.json` 工艺兼容性（L2 敏感/多 IC 板可选建 `chips.json` 跑 `chip_guard.py check`/`compare-sub`，缺手册不硬造）及替代料/BOM 归一说明 |
| G3 布局 | `rules_check.py --live`（P1 尺子校验）、`pcb_routing_guard snapshot` 机械孔基线、功能分区、敏感器件隔离、关键回路、`check-placement` 块级距离结果（若有规则）与全包络 BBox 证据 |
| G4 PCB | `drc_check` 严格零错误结果、基于 `snapshot-board` 一次拉取复用的 `verify-holes` / `check-routing` / `check-diff-pairs`（若有）/ `check-power-widths`（若有）结果、规则预设名、布线定稿后 `pcb_teardrop.py add --manifest teardrops.json` 自动泪滴与铺铜重建后的 DRC 终验（PC-06）、丝印及离线 `render-svg` / 界面人工读图观察（未实看图不得宣称已目视通过） |
| G5 导出放行 | `gerber_guard` 全量输出（含“不评估”清单）、`bom_cpl_guard` 复核结论（SMT 必含）、成本触发项、位于工程目录内的导出包 sha256 与绑定 `process.json` |
