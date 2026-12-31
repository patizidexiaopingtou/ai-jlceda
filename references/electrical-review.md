# 从芯片手册到布局复核

## 先看适用范围

输入为工程的同版快照和独立确认的设计意图。芯片手册逐一核对完整料号、封装、修订、脚表、勘误、布局图和应用条件。板上改了器件、符号、铜区或版本就重新取证。示例不代表项目限值。命令中的 kit 为技能目录。

## 1　提取线索和功能脚

```bash
python -B kit/tools/manual_pages.py --pdf tps62160.pdf --ref U1 --mpn TPS62160 --package DGK --rev SLVSAM2E --page 4 --page 16 --page 26 --json-out sources.json
python -B kit/scripts/electrical_review.py --extract --sources sources.json --json-out clues.json
python -B kit/scripts/electrical_review.py --discover --board board.json --chips chips.json --json-out discovery.json
```

- 第一个命令是可选的本地 PDF 入口，需要支持 layout 提取的 pypdf。只提取指定物理页，参数中的身份信息由调用方提供。手工整理也可按 assets/electrical-sources.example.json 填写，每位号一份文档，pages 以正整数页码为键。多料号分别提取后按不同位号合并，保存原始快照。扫描页、错列、引脚图和跨页表必须回查原页，不能仅靠文字层。
- extract 保留页码、行号、主题、脚表候选、单位和强制或建议用词。只支持部分中英文关键词和单行表格。页内行从 1 起，保留空行。unbound 表示数值缺少本行主语。核对原页上下文，尤其否定、例外、封装和单位。任何线索都不能自动变成硬约束。不能把示例值、经验值、容值或频率当成距离。
- chips.json 沿用芯片卡 chips 数组。每项需 ref、mpn、package、datasheet_rev、category 和 key_pins（功能名对应真实脚号）。discover 从规范功能脚和焊盘网络找外围件，排序量是配对焊盘距离之和。多个同域电容时逐个查设计用途，禁止挑最近的冒充高频去耦。位号模式未识别、别名、NC、同脚多焊盘、外串阻和内部负载等情形需专项复核。
- 使用前核对 discovery 的 unclassified 和 candidates。不允许用 PCB 反推应有连接再自证。按原理图独立建预期网表并核对原生 ERC。

## 2　按任务复核

```bash
python -B kit/tools/electrical_drill.py make example --seed 614
python -B kit/scripts/electrical_review.py --board example/board.json --chips example/chips.json --sources example/sources.json --rules example/rules.json --ground example/ground.json --json-out review.json
```

示例为自造电路。真实任务中，board 和 ground 必须对应同一版和原点，单位 pcb_mil。board 需 revision、pad_centers、tracks、via_centers。焊盘给 ref、pad_number、net、x、y 和 layer。直线给 net、layer、x1、y1、x2、y2、width_mil。贯通孔给 net、x、y、outer_dia_mil。ground 沿用 reference_audit 的已核实连通铜区，原始铺铜轮廓、浮铜和旧版数据均不可用。

rules.json 只填本次真实对象和项目依据，参照合成例。顶层 revision、project_source、checks、quiet 和 reference 缺一不可。project_source 指向已经核准的项目预算。每项 checks 给唯一 id、kind、芯片 ref、pins、nets、citation、source_checked、max_leg_mm 和对应器件。pins 从规范角色映射到芯片卡中的功能名。nets 给各角色独立预期的实际网名。citation 如 "26:20" 指向该文档摘录第 26 页第 20 行，重新提取必须重对位置。source_checked 仅在实际回查并核实适用性后填 true。

|任务|要求|判读|
|---|---|---|
|buck|power_buck，VIN、PGND、SW、FB，指定 cap 和 inductor|仅限已核实集成开关级的同步降压。查输入电容两臂，另量 SW 到电感。查反馈敏感区、输出取样和功率回路。不能套用到升压、外置续流器件或其他拓扑|
|bypass|VDD、VSS 和 cap|每个供电脚分别绑定，不同电源域不能合并。结合偏压下的有效容值、封装和供电参考审查|
|crystal|OSC_IN、OSC_OUT、VSS，给 crystal 和按输入、输出顺序的 loads 数组|仅支持直接相连的晶体与两只外置负载。查两端、各自负载、返回和敏感区。起振裕量、驱动、频偏和实际负载另验|

- max_leg_mm 是本项每条已声明路径的项目上限。无法确认填 null，不能编数字。legs 从焊盘中心沿同网直线端点和贯通孔找最短平面路径，换层计次数，不计孔筒长度。two_legs_mm 仅为两臂平面线长之和。不能据此推导热回路面积或电感。平面连接、弧线、T 形未拆点等无法证实时保留 PATH_UNRESOLVED。
- quiet 每项用 name、bbox、layers 和 allow 指定工程确认的矩形静区、保护层和允许网。实际按线宽和过孔外径检查。检查模拟输入、反馈分压、时钟和晶振周围的干扰走线，另看器件位置和回流。不能从分区要求自行推出切割地平面。
- reference 给 net、signals 和 max_total_gap_mm。按网络累计对层参考铜缺口，未给 --ground、未确认连通或错版时保留待核。覆盖率只量中心线投影。
- 退出 0 REVIEW 可送审，1 BLOCK 有已知冲突，2 NEEDS_EVIDENCE 需补证或输入无效。先查命令是否成功生成报告，再读全部 issues，先排除脚网错误，再查路径和几何。不能为了减少告警改名、改预算或改版本标签。

## 3　保护普通网规划

配套材料齐全时在 board_planner.py 的 --board、--job、--intent、--json-out 命令后同时加 `--chips chips.json --sources sources.json --rules rules.json --ground ground.json`。规划器从原始输入重算，阻断和缺证均停止。受保护的功能脚即使网名普通也不得接管。既有允许网仍可保留，新增普通候选对静区统一避让。无这四项时沿用旧模式，不得声称已做专项检查。改线后重新铺铜、重取快照、独立复核，另跑原生 DRC。

## 原厂资料示例

- [TI TPS6216x SLVSAM2E](https://www.ti.com/lit/ds/symlink/tps62160.pdf) 第 4 页核引脚与封装差别，第 16 页 9.2.2.5.2 区分典型推荐与偏压下的容值，第 26 页 11.1 查 VIN、PGND 输入电容两侧和 AGND 反馈参考。
- [ST AN2867](https://www.st.com/resource/en/application_note/an2867-oscillator-design-guide-for-stm8afals-stm32-mcus-and-mpus-stmicroelectronics.pdf) 修订 25 第 7.1 节及图 13，针对适用器件检查晶体与负载布局、护环、局部参考铜和高频干扰隔离。
- [ADI MT-031](https://www.analog.com/media/en/training-seminars/tutorials/MT-031.pdf) 第 15–16 页，结合具体转换器检查模拟、数字和采样时钟的相对位置和返回路径。

