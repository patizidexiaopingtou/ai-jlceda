---
name: ai-jlceda
description: 嘉立创 EDA 专业版硬件工程与电路设计。当需要绘制或评审原理图、选型和成本分析、调整 PCB 布局布线、验证差分对和等长时序、接手半成品、复核制造文件或回板调试时使用。支持 JLCEDA / EasyEDA Pro 内置 CLI、ERC、DRC、BOM、Gerber、DFM、EMC 和离线验证。
license: MIT
metadata:
  compatibility: Python>=3.8 (stdlib only). Offline calculators, chip/schematic/PCB guards need nothing else; EDA-connected scripts use ONLY the built-in CLI of JLCEDA/EasyEDA Pro >=4.1.70 (no Node, no extension, no gateway/Bridge).
  version: "0.56"
  status: beta
  data_site: jlc.com
  data_retrieved: "2026-10-30"
---

# 硬件设计与嘉立创 EDA

按用户要求交付设计、修复、评审或制造文件。先辨认任务范围、不可变接口、允许变更和验收目标。用实测结果、器件原厂资料、实际板厂工艺与项目约束做判断。示例数值、分期、建议顺序、工具选择和审美偏好可调整。若历史文档与本页冲突，以本页对适用范围的说明为准。

## 按当前问题选入口

| 任务 | 先解决什么 | 按需阅读 |
|---|---|---|
| 接手旧工程、比较版本 | 定位目标板与关联页，辨认已验部分和历史问题 | [旧板恢复](references/revision-recovery.md) · [工作流](references/universal-workflow.md) |
| 选型、成本、芯片特性 | 明确工况、裕量、替换约束、单价与装配代价 | [芯片与替代](references/chip-characteristics.md) · [库](references/library-selection.md) |
| 原理图 | 先理功能、电源域和跨页边界，再做模块图、标注和电气审查 | [分页与图框](references/schematic-layout.md) · [电气评审](references/schematic-review.md) |
| 布局布线 | 先确定机械、回流、关键环与最难通道，按实际冲突回退 | [先后顺序、过孔与美观](references/routing-priorities.md) · [布局](references/pcb-placement.md) · [工艺与丝印](references/pcb-rules.md) |
| 电源、无线、网口与已测旧版 | 区分版本证据，按真实电流、传输、顶底层空洞/禁铺区与回流路径查窄颈、馈线与接口 | [电源与无线接口复核](references/power-rf-audit.md) |
| 差分、等长、特殊布线 | 引脚定通道，时序定分组，先做拓扑和回流，再按预算补偿 | [接口判定表与时延窗口](references/interface-constraints.md) |
| EDA 操作 | 用内置 CLI，核对本机版本、API 签名、单位和返回值 | [运行细节](references/cli-runtime.md) · [接口](references/api-map.md) · [单位](references/units-and-ids.md) |
| 制造、封存、回板 | 工艺声明、独立复查、可追溯输出和上电验证 | [Gerber](references/gerber-export.md) · [BOM/CPL](references/bom-cpl.md) · [阶段记录](references/stage-approvals.md) · [回板及 ECO](references/bringup-and-eco.md) |

## 决策层次

1. **事实与边界**。保留用户明确保留的层数、机械、引脚、已验功能和成本目标。变更要在授权内，不能为消除报错而放宽实际设计规则、隐藏问题或改掉网表。高压、电池、功能安全和认证结论要求相应证据，无法验证时标出受影响范围并推进其余可做部分。
2. **工程目标**。同时优化电气性能、制造、成本、维修和可读性。可用参考板、用户指定风格、交互编辑、局部补丁、脚本、几何搜索、差分联合求解或其他可验证方法。保留选择理由、代价和回退点。工具中的经验阈值用于定位问题，硬限制需要注明适用条件和依据。
3. **任务范围**。L0 局部编辑关注受影响对象，L1 设计或评审覆盖相关依赖，L2 制造封存才使用完整的工艺与放行流程。阶段顺序可重排或迭代。缺少某项证据时仅暂停依赖它的结论或动作。已有授权无需重复确认。工作流记录使用真实用户答复，不能编造签审或绕过撤销。

## 接续项目与证据复用

接手或继续工程时先找项目验证台账、变更记录和基线文件。按板卡、版本、装配选项、测试条件及受影响依赖判断能否继承。已经证实且适用的结论直接引用，优先处理未决项和发生变化的部分。完成有验证价值的工作后同步更新项目记录，保留历史证据及重验触发条件。不要把旧版实测扩展为新版通过，也不要因缺台账停工。详见[验证台账与增量复验](references/verification-ledger.md)。

## 落图与验证

- 写前核对工程、板名和文档 UUID，保存可恢复的快照及原始 ERC/DRC。多板工程不要按页签名猜测。处理旧线时识别锁定物、孔槽、铜皮、泪滴和功能性地孔。可用 verify-frozen 比对非目标范围。
- 动原理图先弄清已装选项与 PCB 的关系。用 sch_pcb_sync_guard.py 对账器件、引脚、网络和采购字段。核实差异前不得盲导。DO_NOT_IMPORT_TO_PCB 时不调用整板导入，隔离差异后仍可优化与之无关且可验证的路径。
- 先生成可检查的候选，结合编辑器能力选择批量大小。图元 API 存在依赖时先建被引用对象，完整源文件可整体校验后写入。写前比对实时版本，目标变化先重新定位或合并差异。失败与超时先查回读状态，避免重复写入。
- 核实持久化，重铺受影响铜区并检查引脚、飞线、DRC、机械间距和特殊接口。铺铜管理坚持“显式禁铺管净空、非禁铺区能铺尽铺”：逐块按物理与安规第一性原理独立裁决禁铺去留（不盲从旧锁定块），所有确需避铜的隔离磁件中带、高压跨接、屏蔽孔、板载天线辐射体与机械净空用显式锁定禁铺区声明，非禁区孤岛按需分两轮跳板补齐安全缝合地孔并实测双面有效落铜，不靠偶然孤岛删除维持净空。原理图还要做页面视觉复核和 ERC。每轮可比较增量，最终同时报告历史遗留、剩余风险和未测项。输出整工程时核对导出包内的目标文档与画布。
- 对已有工程避免无关的重排、删改和反复重算。需要查新证据、发现冲突或基线失效时可重检。脚本失败应区分工具不适用、输入不足和真实设计问题。

多页美化时用 [分页与图框](references/schematic-layout.md) 中的说明页声明和逐页增量复查。只读复查先用实际活动板建立基线，再按 [版本与制造层交叉核验](references/review-crosscheck.md) 核对端口、屏蔽、装配和回流。改线后用 scripts/pcb_track_compare.py 对照目标稿与活动板回读，排除自动分段留下的多余支路。双层差分先用 scripts/pcb_pair_chain.py 筛查路径，再按复查指引核对端点、换层、邻线和整条线宽的主地覆盖。

## 工具边界

内置 CLI 客户端保护针对具体存在风险的订单、自动布线和不稳定导出接口。PC-09 适用于客户端的 autoRouting / startAutoRouting 调用，自主设计和离线优化可自由选择。未经授权不下单、不对外发送设计数据、不结束用户会话。详细场景见 [能力边界](references/capabilities.md) 和 [资料来源](references/spec-provenance.md)。

## 常用命令

以下为按需工具示例，$S 指技能目录。离线脚本使用 Python 3.8+ 标准库。其他离线方法可另选合适的环境。


```bash
# 1) 确定性硬件计算、走线顶点辅助与芯片守卫（离线 JSON 输出）
python $S/scripts/hw_calc.py trace-width --current 2.0 --temp-rise 10 --copper-oz 1 --length-mm 100 --round-trip --max-drop-v 0.05
python $S/scripts/hw_calc.py route-path --x1 10 --y1 10 --x2 25 --y2 18 --pad-a-exit 0.8 --pad-b-exit 0.8 --chamfer 1.2
python $S/scripts/hw_calc.py fanout-gap --kind bend --x 0.5 --y 0.25 --width 0.15 --gap 0.15
python $S/scripts/hw_calc.py i2c-pullup --vdd 3.3 --cb-pf 100 --mode fast
python $S/scripts/hw_calc.py ldo-thermal --vin 12 --vout 3.3 --iload 0.15 --rja 90 --tamb 50
python $S/scripts/hw_calc.py buck-inductor --vin-max 24 --vout 5 --iout 1.0 --fsw-khz 500 --ilim-max 2.5
python $S/scripts/hw_calc.py boost-inductor --vin-min 5 --vout 12 --iout 0.5 --fsw-khz 500 --ilim-max 3.0
python $S/scripts/hw_calc.py tvs-chain --vin-max 15 --vrwm 15.5 --vbr-min 16.7 --vc-max 24.4 --ic-abs-max 28
python $S/scripts/hw_calc.py via-current --current 2.0 --drill-mm 0.3 --plating-um 20 --barrel-model internal
python $S/scripts/hw_calc.py bulk-cap --i-peak 0.5 --duration-us 10 --cap-uf 100 --esr-ohm 0.05 --max-drop-v 0.1
python $S/scripts/hw_calc.py clearance --voltage-peak 48 --coating coated --actual-gap-mm 0.2
python $S/scripts/chip_guard.py check --chips chips.json --process process.json
python $S/scripts/chip_guard.py compare-sub --orig orig.json --sub sub.json
# 2) 原理图版面体检与 SCH↔PCB 全维度同步守卫（零配置；迭代改图传 --baseline 零新增退 0）
python $S/scripts/schematic_aesthetics_guard.py --json-out sch_aesthetics.json [--baseline prev.json]
python $S/scripts/sch_pcb_sync_guard.py [--board <板名> | --all-boards] [--baseline-erc prev_erc.json] --json-out sch_pcb_sync.json
# 3) PCB P1 规则尺子直读 + 一次全板快照 + 旧板冻结保护 verify-frozen + 一键七维综合守卫 audit-all + 离线 SVG 预览 + 泪滴 + DRC
python $S/scripts/rules_check.py --live --process process.json --save-config rules.json --json-out p1_rules.json
python $S/scripts/pcb_routing_guard.py snapshot --out mech_baseline.json
python $S/scripts/pcb_routing_guard.py snapshot-board --out board.json
python $S/scripts/pcb_routing_guard.py verify-frozen --baseline board_v0.json --current board.json --mutable-nets <变动网> --mutable-comps <变动件> [--allow-low-speed-adjust]
python $S/scripts/pcb_routing_guard.py check-overlaps --input board.json
python $S/scripts/pcb_routing_guard.py audit-all --input board.json --baseline mech_baseline.json [--placement-rules placement-rules.json --power-rules power-widths.json] --json-out pcb_audit.json
python $S/scripts/pcb_routing_guard.py check-routing --input board.json --json-out routing.json [--only-nets 5V --baseline prev.json --exempt-nets RF_ANT --allow-right-angle]
python $S/scripts/pcb_routing_guard.py render-svg --input board.json --out board_preview.svg
python $S/scripts/pcb_teardrop.py add --manifest teardrops.json [--input board.json --dry-run]
python $S/scripts/cli_client.py health && python $S/scripts/drc_check.py [--baseline prev_drc.json]
# 4) 制造导出、独立复核、L2 门禁与本地封存（Gerber/BOM/CPL 须在工程目录内）
python $S/scripts/workflow.py init <工程目录> --apply && python $S/scripts/workflow.py plan --task list
python $S/scripts/export_gerber.py --out <工程目录/gerber.zip> && python $S/scripts/gerber_guard.py <zip> --process process.json
python $S/scripts/export_bom_cpl.py --out-dir <工程目录> --prefix <名> && python $S/scripts/bom_cpl_guard.py check --bom b.csv --cpl c.csv --gerber <zip>
python $S/scripts/workflow.py confirm <工程目录> --gate G1 --choice 1 --user-reply "<用户原话>" --bind process.json
python $S/scripts/release.py <工程目录> --version V1.0 --gerber <工程内.zip> --bom <工程内.csv> --cpl <工程内.csv> [--apply]
```


## 统一退出码与放行边界

- **全脚本统一退出码**：`0` = 声明范围内无硬阻断（允许 WARN；`--baseline` 增量模式为零新增阻断）；`1` = 检出硬违例（BLOCK）；`2` = 缺声明/缺证据/输入非法/CLI 异常（BLOCKED / NEEDS_EVIDENCE）。
- 退出码 `0` **不代表电路正确，也不代表可直接量产**；C 编号实物匹配需以板厂下单页为准；本 skill 不替代实机测试、专业电磁/热场仿真与官方认证。
