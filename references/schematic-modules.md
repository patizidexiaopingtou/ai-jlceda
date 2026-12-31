# 原理图模块与供电工况复核

## 入口

- 从零开始时先根据需求、器件资料、真实脚表和电源域写 intent.json。每个模块先确定位号、脚号和独立目标网。不要先复制实际网表再拿它验证自己。
- 要复核同版原理图、PCB、上下电时序，用四份独立输入。已有 sch_pcb_sync_guard 采集结果也能按画布唯一标识匹配。仅做同步检查时无法判断两边共同接错。
- 只给意图可生成连线预期和参数试算。缺少回读和实测时保留 NEEDS_EVIDENCE。0 REVIEW 仅可送审，1 BLOCK 为已知冲突，2 表示缺证或无效输入。无效输入可能没有输出文件，切勿复用旧文件。

```bash
python -B kit/tools/schematic_drill.py make demo --seed 713
python -B kit/scripts/schematic_modules.py --intent demo/intent.json --sch demo/sch.json --pcb demo/pcb.json --states demo/states.json --batch-out batch.json --json-out report.json
python -B kit/scripts/schematic_modules.py --sync captured.json --json-out diff.json
```

演示题 711 含共同错网、误接 NC、参数和时序冲突。712 缺少证据，713 是完整合成例。全是教学数据，不能移植数值。可在另一目录用同一种子的 grade 复核实操答卷。

## 1　六类基础模块

绑定表在 assets/schematic-modules.json。每个实例写唯一 id、kind、bind、nets、params、basis。basis 记录具体手册版本、适用工况与预算出处。bind 中功能脚填真实位号.脚号，阻容填有方向的两脚数组，索引 0 和 1 分别对应数组前后位置。nets 为端口到实际网名的映射。同一供电脚可被多个模块引用，但不能跨网。不同模块复用网名会形成真实并网，按通道核对命名空间。

|kind|自动量测|需要补查|
|---|---|---|
|feedback|按参考上下界、目标和下臂阻值反算上臂，并按阻值容差筛选|限带独立取样脚的可调反馈，核偏置、漏电、补偿和保护|
|divider|按输入上下界与两臂容差求空载采样范围|采样电容、负载、输入阻抗和功耗|
|i2c_pullup|按最弱灌电流与上升时间约束求等效阻值区间，逐线核并联上拉|电压域、泄漏和从机单独断电|
|rc_filter|理想源、高阻负载下按 R 和 C 两端容差求单极点截止范围|源阻抗、偏压和采样建立时间|
|bypass|比较已核实的有效容值下限与需求|电容的偏压、温度、老化和实际布局|
|series_io|单向串阻接口，筛查源域有电而接收域掉电|输入允许电压、实际钳位、共享注入和总线时序|

**参数和单位**　bom 只列上述模板直接绑定的阻容。每项含 value 与 tol_pct，分别为阻容值字符串和容差百分数。电阻示例 1k5、1500Ω，电容示例 100nF、0.1µF。裸数电容或料号编码不能猜。stock_ohm 为实际允许的阻值数组，按原器件相同容差试算。候选未检查库存数量、材料、功耗、封装和稳定性，不能直接换料。

I²C 每根线独立建一个实例，parallel_ohm 是其余并联上拉的阻值上下界数组，例如 [[4653,4747]]。明确无其他上拉才用 []。tr_max_ns 取适用标准、器件及项目三者中限制最严的值。feedback 的 vref_v、divider 的 vin_v 和允许电压窗口均为 [最小,最大]。未知有效电容下限写 null，禁止以标称值替代。

参考 [TI SLVA689A](https://www.ti.com/lit/an/slva689/slva689.pdf) 上拉计算及其第 5 页算例、[TI TPS62160](https://www.ti.com/lit/ds/symlink/tps62160.pdf) 的可调版本脚表、反馈与取样要求。超出模板的拓扑另审，不强套。

## 2　完整引脚与绘图

板级意图其余字段为 board、revision、pins、nc、sequence。pins 补充模块外的所有脚网，nc 按脚写明留空依据。NC 与没导出这个脚分别处理。每份快照携带可核实的 board 和 revision。分开的 sch 和 pcb 采用单板 components 对象，每项包含 props.Designator、阻容的 props.Value、pinInfoMap 中按脚号索引的 net。留空网写空字符串。PCB 也可用 pad_centers，但没有阻容值时保留缺证。多板原始记录用 --sync，按全部画布位号与唯一标识匹配，歧义停下。带意图的 --sync 还要有独立版本标识。

1. 查看两边各自缺脚、多脚、接错网和 NC 上网，再看 SCH_PCB_DIFF。两边一致也要逐脚满足设计意图。确有别名须保留核对依据。未经确认的自动网名变化不能忽略。
2. 模块 results 用设计 BOM。实际阻容与设计不一致时保留 PART_VALUE，并按原拓扑和容差在 alternate_values 里重算用于定位。若拓扑已变，不能把重算结果当实物测量。
3. 连线示例采用局部已放置符号的脚位快照。板号、版本和脚号保持一致。对目标网指定 --draw-net，必须覆盖该网全部端点。跨页、非正交、同网多处标签或需连接既有导线时转专门流程。不要删掉其他引脚和障碍来获得直连。

```bash
python -B kit/scripts/schematic_modules.py --intent demo/intent.json --sch demo/sch.json --pcb demo/pcb.json --states demo/states.json --pins kit/assets/schematic-pins.example.json --draw-net SDA --draw-net SCL --draw-net TX --draw-net RX --json-out drawing.json
```

drawing.expected 和 drawing.contacts 应逐网一致。新建三端分支优先做清晰 T 结。脚号与线段不符、断口、不同网交叉时拒绝。示例不含全部引脚、文字和电源连接。真实页还要检查标注、层级、ERC 和保存重开后的网表。整板 batch.json 不能直接当成本页局部接线任务。

## 3　上电、掉电和异常工况

在 sequence 中明确每对事件的 before、after、min_us、max_us、id 和 basis。上限无限制写 null。同一工况按同一个时间原点记录阈值穿越时间，事件用 up:网名、down:网名 或 fault:网名。states.json 用 source 标注测量或预算出处，events_us 按事件给非负 [最早,最晚]。时间预算并非实测波形。最小间隔用后事件最早时间减去前事件最晚时间，最大间隔反过来取最坏组合。越界表示不能保证设计窗口，不能推断每次启动必然失败。缺阶段或缺时刻应补证。

series_io 的 model 只能按器件资料确定。clamp 使用最小钳位压降、最小串阻和最高输出，假定接收轨为零，筛查注入限值与最小负载。ioff 只在手册明确给出断电输入容限和漏电上限时采用，unknown 留待复核。多路共用掉电轨须进一步汇总。模块 fault_check 是人工故障检查提示，不是电路仿真结果。

参考 [ADI 多路电源时序](https://www.analog.com/en/resources/analog-dialogue/articles/complex-power-supply-sequencing.html) 和 [TI 断电保护说明](https://www.ti.com/document-viewer/lit/html/SSZTAP0)。最终还要做原生 ERC、DRC、实铜回读及实测。

