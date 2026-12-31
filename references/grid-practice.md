# 虚拟整板盲测

只适用于明确规定 1 mm 整数网格、矩形、两层、虚拟功能焊盘的合成训练题。不能用来导入或替代真实 EDA 板。只交本地离线结果。以 kit 为技能目录示例。

1. 先写 draft.json。按任务独立选型、列出电路的功能脚和网名。先对照需求逐项检查，特别是电源域、复位、使能、收发方向、偏置、续流极性、晶体负载和空脚。把需要核查的实物型号、额定值及手册依据列入 notes。禁止把未核型号说成验证通过。
2. 整板试排。只在新目录输出，不会覆盖输入。

```powershell
python -B kit/scripts/grid_plan.py draft.json trial
python -B kit/scripts/grid_verify.py trial/board.json --intent draft.json
```

3. 只读 trial/audit.json 的 status、issues、moves、per_net 和 evidence。evidence 按型号列出待查原厂证据，空数组也不表示选型通过。用 --intent 另比板框、位号、原始引脚顺序、网名、器件值及固定件姿态。此处只检查与初稿的一致性，初稿中的错误仍须独立排查。检查功能意图及重要网的实际走线，不按评分单独放行。查看 schematic.svg 功能脚标签连接图、top.svg 和 bottom.svg。REVIEW 只表示网格拓扑满足条件。若输出 partial.json，先检查单脚网是否漏件、锁定位置和同名歧义，修正草案换目录再试，保留原始证据。绝不为布通而删网、虚接或改变固定接口。无解交代未布通的网络。按题面要求把已复核的 board.json 复制到约定位置，附自检和剩余风险。

## 输入

顶层 width、height 为整数格，parts 是数组，notes 是待核字符串数组。tracks、vias 省略或为空数组。每个器件只用 ref、value、x、y、pins，可选 flip、edge、locked、note。pins 是按插入顺序的功能脚名至网名对象，脚名每件唯一，全部用非空字符串。坐标原点在左上。前半数向上取整为左列，余下为右列，分别在中心横向偏移 2 格，列内纵向居中间距 2 格，flip 为 true 交换列。所有焊盘在顶层，向外水平引出，禁止从器件本体下方穿越。训练题额外避让顶层焊盘的底层投影，命中 PAD_PROJECTION 时调整走线路径。这是合成题的保守规则，真实板依项目层别和禁走区执行。板边留一格，每件留出两侧引线位置，位号不能有句点。脚数 1–64，单板最多 150 件。

固定位置直接给 locked 为 true。位号前缀 J、CN、P、USB、CON、MH 后接数字或下划线的接口默认保留原位置与方向。只有任务准许沿边移动才指定 edge 为 left、right、top 或 bottom，或明确允许自由试放时写 locked 为 false。板边窗口是硬约束。其他器件按初稿和两种邻近权重确定候选。对每个布局先走关键网，再对失败网及与其冲突的网重排，最多 16 轮。只保留没有共点的整网。依次比较违规、未净网数、问题数、关键网过孔和长度、总过孔、线长加两倍段数、移动量。角色从功能脚和网名保守推测，不能推断额定值或替代手册。

## 型号与物理引脚

按精确型号命中 assets/package-profiles.json 才能做已录入功能的冲突检查。SHARED_PIN_SPLIT 表示一个实际引脚被分配到不同网，UNAVAILABLE_FUNCTION 表示该封装缺少声明的功能，PACKAGE_PIN_NUMBER 表示芯片卡和已核实脚号相矛盾。查看报告中的 source 和 locator。先纠正选型及外围再重跑，不得只改拼写掩盖问题。当前只覆盖 STM32G031K8U6 和 STM32F103C8T6 的部分功能。对未命中、缺脚、引脚复用、重复电源和裸焊盘需要另外核对。不得把未录入的器件判为已验证。

## 转入真实工程时

实际板不要套用虚拟几何。若有 pcb_mil 板快照、芯片特性卡和手册摘录，可生成独立复核所需的候选条目。格式见 electrical-review.md。输出的 draft 里保留空的项目来源、预算和未确认原文。多解或身份不符的芯片不自动绑定。

```powershell
python -B kit/scripts/constraint_draft.py --board board.json --chips chips.json --sources sources.json --json-out constraints-review.json
```

缺证退出 2 是预期行为。用原理图意图、原厂文档和项目实测要求逐项复核，补足静区与参考面及其它未分类器件，再用 electrical_review.py 复查。禁止从现有 PCB 复制网名当独立意图，禁止把示例参数当强制约束。历史反例见器件手册 [TI LM2596 第 9.1.3 节](https://www.ti.com/lit/ds/symlink/lm2596.pdf)。选到该系列时复核输出电容类型与 ESR 上下限，仅填标称容量不足以确认稳定性。