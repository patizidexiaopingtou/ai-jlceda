# M1/M2 导出与复核 Gerber（BOM/坐标见 bom-cpl.md）

> **与嘉立创 DFM 客户端的分工（优先使用 DFM，避免双口径冲突）**：
> - **Windows 本机已装嘉立创 DFM 客户端时**：直接用 `python $S/scripts/jlc_dfm_check.py run --from-eda --out-dir <工程目录/dfm-check>` 一键导出 Gerber 并做官方全量 PCB DFM 检测（线宽/线距/焊盘距焊盘/孔环/阻焊桥/开窗露线/丝印距焊盘与孔/槽宽/无连接过孔全权交给 DFM），`gerber_guard.py` 只需加 `--structure-only` 校验包结构完整性，不再拿近似几何反推与 DFM 打架。
> - **无 DFM 客户端环境（macOS/Linux/CI）**：使用下方 `gerber_guard.py --process process.json` 作为离线降级保底。

## 步骤

```bash
# 0) 准备工艺声明（用户给，不猜）：assets/process.template.json → process.json
# 1) 预检：原生 DRC 清零
python $S/scripts/drc_check.py
# 2A) 主流程（Windows 有嘉立创 DFM 客户端）：一键导出 Gerber + 跑 DFM + 导出解析 dfm.zip
python $S/scripts/jlc_dfm_check.py run --from-eda --out-dir <工程目录/dfm-check> --json-out <工程目录/dfm-check/dfm_summary.json>
# 2B) 离线/无 DFM 客户端降级：仅导出 + gerber_guard 反推复核（拒绝覆盖已有文件）
python $S/scripts/export_gerber.py --out <新目录>/<项目>_<日期>.zip --name <项目名>
python $S/scripts/gerber_guard.py <zip> --process process.json [--extra-measurements m.json] [--strict]
```

`export_gerber` 产出 zip 与 `.manifest.json`（sha256、文件清单、EDA 版本、导出时间、工程名）。**导出成功 ≠ 内容正确**，必须过 `gerber_guard`。

## gerber_guard 覆盖范围

| 能做（从文件反推） | 不能做（必须 EDA API / 几何运算 / 人工，报告会逐项列出） |
|---|---|
| 文件清单齐全、内层数与声明层数一致（含单层板） | 线距 `min_track_space` |
| 单位/坐标格式一致、M02/M30 收尾、无空文件 | 焊盘到线距离 `min_pad_to_track` |
| 板框闭合（端点度数奇偶）与外接尺寸 | 丝印字高 `min_silk_height` |
| 铜层近空 / 无走线告警 | 阻焊开窗扩展 `min_mask_expansion` |
| 最小线宽（圆光圈 D01 画线）、丝印**文字**线宽 | 无铜孔焊环 `min_npth_ring` |
| 最小金属化孔、插件孔、NPTH 孔、槽宽 | 电路功能、SI/EMC/热 |
| 过孔数量（可与 EDA API 的过孔数交叉核对） | |
| **阻焊桥 `min_mask_bridge`**（焊盘开窗外接框近似） | |
| **铜到板边 `min_copper_to_edge`**（正片走线外缘扣半线宽、铺铜轮廓与焊盘边缘到板框距离） | |
| **过孔外径 `min_via_outer`、孔环差 `min_via_outer_minus_drill`**（按正片铜层分别匹配取最小） | |
| **孔边到孔边间隙 `min_via_hole_edge_gap` 与插件孔距 `min_th_hole_gap`**（两两中心距减半径和） | |
| **插件孔焊环 `min_th_annular`**（PTH−Via 分离后，矩形/椭圆按短边取最小） | |
| **丝印到露铜焊盘 `min_silk_to_pad`**（同面配对 `GTO↔GTS` / `GBO↔GBS`，不跨正反面误报） | |

缺证据项默认以“局部模式”出报告（明确标 `NEEDS_EVIDENCE`，**不代表通过**）；`--strict` 下任何适用规则缺证据即 `BLOCKED`（退出码 2）。可用 `--extra-measurements` 补充来自 EDA API 的实测值（单位 mm）。

## 版本差异（实测）

| 项 | EDA 3.2.149 | EDA 4.1.93 |
|---|---|---|
| 坐标格式 | `FSLAX26Y26`（2:6） | `FSLAX45Y45`（4:5，与官方默认一致） |
| 钻孔文件 | `Drill_PTH_Through.DRL` + `Drill_NPTH_Through.DRL` | 另有 `Drill_PTH_Through_Via.DRL` 与 `Gerber_DrillDrawingLayer.GDD` |
| 导出文件数 | 13 | 15 |

重要：`Drill_PTH_Through_Via.DRL` 是 `Drill_PTH_Through.DRL` 的**过孔子集**，不是"另一半"（实测 PTH = 0.305mm 孔×51 + 1.5mm 孔×2 + 0.6mm 槽×4，Via = 0.305×51，过孔数 51 与 EDA API 一致）。插件孔最小孔径用"PTH 按孔径个数 − Via 按孔径个数"反推；`G85` 写法的是**槽**，宽度单独统计，不混入孔径。**上述具体数字来自开发期演示板（不是用户设计），只说明解析关系，不代表一般工程的预期值。**

## 解析注意（已固化在代码）

- 光圈选择写作 `G54Dnn*`（旧式），不是 `Dnn*`。
- `G36…G37` 内的 D01 是铺铜/多边形轮廓，不计入走线宽度。
- 丝印层按 `G04 <段名> Start*` 分段：**官方规范是“字符粗细”**，只用 `Text` 段；元件轮廓(`PolygonModel`)等图形的细线只作提示，避免误报。
- 只支持前导零省略 + 绝对坐标（`FSLA`）；其他格式 `BLOCK`，不得当作通过。
- **圆弧（`G02/G03`）按 10° 离散成折线**再参与几何计算：异形板框（如圆形板）若把弧当直线，板尺寸会被严重低估、铜到板边会误报。板框尺寸取 `segments` 端点（含弧顶），不是 `points`。
- **圆形开窗的间距用圆心距减半径和**，不用外接框（斜向排列的圆开窗外接框会重叠而误判为 0）；矩形/椭圆仍用外接框。
- **未识别的 aperture 宏会显式告警**（`GB.APERTURE.UNKNOWN` WARN），不会静默当 0 尺寸——这类开窗不计入阻焊桥/丝印，结果可能不完整。支持的宏：`C`/`R`/`O`/`Rect`/`RoundRect`/`Oval`。
- **`Rect`/`RoundRect`/`Oval` 宏必须解析尺寸**：真实阻焊/铜层大量使用 `RoundRect`（参数=线宽X$2X$3X$4X$5，外接=2·max|对角|+线宽）、`Oval`（v4.1+ 旋转椭圆焊盘，参数=直径X$2X$3X$4X$5，外接=2·max|端心|+直径）与 `Rect`（宽X高X旋转角）。若当成 0 尺寸点，阻焊桥/丝印到焊盘会失真。圆角矩形/斜椭圆的外接框会轻微低估角部间距，结果以 EDA DRC 为准。
- 圆弧板框的外接尺寸为近似值。

## 放行（G5）

汇报：`gerber_guard` 全量输出（含"不评估"清单）、成本触发项（如 0.15mm 孔）、导出包 sha256、板框尺寸与用户声明是否一致、导出时间与 EDA 版本是否对应当前设计。之后用 `release.py` 封存（见 universal-workflow）。是否上传嘉立创、是否下单由用户自行决定，本 skill 不参与。

> **本节引用的阈值来自 `data/*.json`（`data/jlc-gerber-layout.json` 与 `data/jlc-pcb-capabilities.json`），人读表不得手改**；改动规范必须改数据文件后重跑 `scripts/spec_check.py --validate-data`。

注：表中“不能做”的几何项（线距、焊盘距、丝印字高等）按维护者的决定交给 **EDA 自身 DRC**；阻焊桥、铜到板边、过孔外径/孔环/孔边距已由 `gerber_guard` 反推——其中阻焊桥为**焊盘开窗外接框近似**（异形/大面积开窗、过孔开窗不计入），孔环匹配依赖 DRL 孔位与同心焊盘（无 `*_Via.DRL` 时不反推插件孔焊环），最终以 EDA DRC 与工厂确认为准。`gerber_guard` 报告里的“未覆盖”清单是提示，不是缺陷。
