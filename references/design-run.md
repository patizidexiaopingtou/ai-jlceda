# 可恢复的离线设计任务

已有任务包时，在包的上级目录执行下列命令。把 A 换成实际目录，$S 指技能根目录。

```powershell
python -B "$S/scripts/design_run.py" A
```

只读包根目录的输入，独占包内 _review 子目录。一次仅运行一个进程。完成后读 _review/state.json 的 status、next、action 和 steps 内的 file。对应报告和 view 指向的 SVG 都在 _review 下。可用 --step 只做一个新步骤，IN_PROGRESS 时重复原命令。--fresh 从头重算，不与 --step 一起用。正式复核使用 --fresh，缓存供本地续做，不能信任他人提供的缓存。退回旧方案时恢复该版完整输入并复算，禁止把旧报告移作新输入。

每包一个目标。task.json 只写三个键，例如 `{"board":"demo","revision":"B","goal":"routing"}`。绑定同板同版的原始材料，禁止给不明来源的数据补造版本。每个输入文件均为 JSON。下面列文件名时省略 .json。

| goal | 文件 | 自动顺序 |
|---|---|---|
| sync | sync | 原始工程同步检查（schematic-modules.md），原始文件未带版号时需要另核来源 |
| circuit | intent、sch、pcb、states | 独立电路核对（schematic-modules.md），无测量值时用带身份的空事件表 |
| drawing | circuit 全部文件，另加 pins、layout | 电路通过后在局部空白区试对齐、画线、反查触点 |
| survey | board、constraints | 只按 constraints.roles 盘点网络 |
| routing | board、job、constraints | 盘点、拥堵预测、竞争、从原始板重新应用移动并核对获选几何 |
| copper | traces、ground、limits | 从合并铜正片扣钻孔、接通镀孔、逐锚点标网、测量对层缺口 |

板快照 board、走线 traces 和铜面 ground 顶层均加 board 与 revision。输入或脚本变化时重跑相关阶段及后续阶段。BLOCK 查看该步报告，NEEDS_EVIDENCE 先看 action 和 issues，仅修复已核实的输入。两种情况都不沿用之前的候选，不自动重试写板。REVIEW 只允许进入人工复核，ready_to_write 永远为 false。已通过的其他独立任务可以继续。报告中 cases 为本地经验提示，按证据等级复查，不能自动消警。

## 布线评分与图

沿用整板规划（board-planning.md）格式，constraints 为其中的窗口意图。只处理已确认的普通双端网。先完成关键网络和禁区的专项复核，把确认的禁区写入 board.route_zones。若已有专项复核输入，附 electrical.json，内容同 board_planner 的 electrical_inputs 字典，试排与复验都会重算并拒绝受保护网。不得把特殊网重命名为普通网。分层截面使用所有可识别普通双端网的端点弦估算需求，红色表示超载，黄色表示刚好用完，绿色表示有余量。悬停看对象。预测不能作为硬性布通证明。候选图仅叠加当前窗口的直线、孔、器件和焊盘，底层用绿色，禁区和孔槽另看原始数据。

同预算尝试原位和最多五个窗口组合，比较长度余量、拥堵优先、逆序三种次序，复用原有局部重排。硬约束淘汰优先，重复几何单列。合规后才计分。端头合规 15，过孔 10/(1+孔数)，直达率乘 8，转折估算 7/(1+平均额外段数)，最小截面余量 s 计 5s/(1+s)。只比较同一任务，分母 45，不换算百分制。回流、关键回路、隔离 55 分未计入，必须另审。高分不能覆盖未核事项。audit 从线段和过孔重算路径、间距与预算，与搜索共用部分几何函数，仍须原生 DRC。

## 原理图局部对齐

pins 沿用模块引脚快照（schematic-modules.md）。只移动 windows 指定且 locked 为 false 的符号。layout 示例为
`{"nets":["SDA","SCL","TX","RX"],"windows":{"U3":{"dx":0,"dy":60}},"frame":[0,0,700,560],"gap":10}`。
单位 sch_10mil。图框内须无已有线、文字、标签和其他障碍，符号及引脚框需完整。最多四个符号，各轴按原位和最近的同网脚对齐，最多试 64 组。先排除重叠和错接，再比较告警、线段数、长度和移动量。检查未包含的引脚、文字及整页 ERC。

## 正片与钻孔

此分支可选 Shapely 2，未安装时返回缺证。单位 pcb_mil。参见 对层参考铜（module-routing.md） 多边形格式。ground.layers 改为已完成极性处理、尚未扣孔的两面实际正片，包含所有网络，不接收原始 Gerber 语句。source 取 gerber、rebuilt 或仅供练习的 synthetic。要求 reference、positive_image、drills_complete、anchors_complete 和完整数据，后三个布尔声明必须有来源。drills 为 x、y、diameter、plated 对象数组，仅支持圆孔。anchors 是含 x、y、layer、net 的已核实触点，通孔触点取环铜内实点。无锚点铜组不当作地。镀孔全周 1% 半径接触带仅作几何见证，不能证明工艺环宽。混网或地锚点分裂阻断。信号中心线必须落在同名信号铜内。limits 示例为 `{"nets":["DATA"],"max_total_gap_mm":null}`。缺口上限按项目填写，null 仅测量。蓝色为抽查直线，红色为缺口。回流电流、绕行距离、弧线、阻抗及镀层质量均需另验。

## 独立练习

```powershell
python -B "$S/tools/review_drill.py" make sample --seed 829
python -B "$S/tools/review_drill.py" grade sample --seed 829
```

两命令之间由待测模型按 sample/task.md 执行。make 自动生成含 scripts、assets、data 和相关说明的 kit。仅给执行者任务和 kit，保留出题程序与评分预期。复核实际命令、输入未改、结果文件和独立期望。四题为合成测试，不外推到真实整板。