# 多器件摆放、留通道与重铺后复核

## 先确定移动范围

拿整板的同版数据做背景，标明固定接口、孔位、禁区、关键环路和被冻结的布线。先识别共享瓶颈的器件。必须保持相对位置的器件放入同一个刚体，能独立取舍的分别建组。板框、特殊网络和冻结部分不能为凑候选而删改。先解决出口方向，再看器件之间是否还有连续走线空间。

适用于两层矩形板、同级未布普通双端贴片网。逐件确认锁定状态、封装原点、本体禁区、焊盘方向和随动对象。每个目标网至少一个移动端，另一端可以固定，也可以属于任一移动组。移动件全部引脚都要纳入。已有铜、异形板、特殊网络、关联禁区随动和真实覆铜板另审。

沿用单件试排的 board.json、job.json 和 intent.json 通用字段。用下面两项**替换** intent 的 ref 和 poses。示例单位 mil，仅用于演示。

```json
{
  "groups":[
    {"refs":["R1"],"pivot":[296,376],"poses":[[0,0,0],[0,-80,0]]},
    {"refs":["R2"],"pivot":[496,216],"poses":[[0,0,0],[0,80,0]]}
  ],
  "cuts":[{"name":"window","axis":"x","at":296,"span":[352,400],"layer":1,"reserve":1}]
}
```

- 每组先绕公共 pivot 旋转，再相对原位平移 [dx,dy]。角度取 0、90、180 或 270，正 90° 把 +x 转向 +y。若两器件需一起转，写成一组 refs 为 ["R1","R2"]。脚号、层和分组顺序保持不变。只有所有器件到达终态后才检查碰撞。
- 允许 1–4 组、2–8 个不重复器件。每组第一项必须是原位。所有组的姿态数相乘得到 2–24 种组合，每种重新试走。控制规模时优先保留原位、面向对端和向瓶颈两侧退让的姿态。
- 沿连接器出口、窄颈或后续总线路径放 1–16 个横截面。axis 为 x 表示固定 x=at，span 给 y 范围。axis 为 y 时相反。reserve 写后续任务必须容纳的同宽普通线数，0 表示仅观测。跨多个位置的通道要沿途多测。

```bash
python -B kit/scripts/layout_trials.py --board board.json --job job.json --intent intent.json --json-out layout.json
python -B kit/scripts/layout_trials.py --replay layout.json.case.json
```

截面上扣掉固定铜、候选铜、孔、焊盘、本体和禁区。每段宽 W 的开口两边各扣一个净距 g，相邻线也留 g。线宽 w 下按 max(0, floor((W−g)/(w+g))) 加总得到 slots。斜线、圆孔和边界用保守包络。spare 等于 slots 减 reserve。任何截面为负时该组合淘汰。其余先比过孔数、底层占用，再比最差截面的余量，之后比段数、线长及姿态变化。局部容量不能保证存在端到端路径。

输出的 poses 与输入分组顺序对应。先查每网代价和被淘汰的 reason。无基准不报改善比例。只有原位更好时也保留原位。没有可选组合时保留 BLOCK，回查瓶颈而不擅改预算。只要有淘汰项就生成本地回放文件，含工程原始数据，留在受控目录。

## 重铺后核实际落铜

布局与铜复核分开。对每个有依据复核的版本，重铺、保存、重开，回读同一版直线及已证明接地连通的实际铜区。旧版铜不能证明新布局。两个输入都用同一坐标原点、方向和 pcb_mil。revision 取实际版本标识。核对板名、来源、层、单位和快照后再执行，脚本只比对版本字段。

- traces.json 含 revision、unit、tracks。每段提供 net、layer、x1、y1、x2、y2。输入必须覆盖目标网络的全部直线，不能把补偿弧线当成直线。
- ground.json 含同版 revision、unit、reference 网名、source 和 connectivity_verified。source 可用 gerber、rebuilt，练习用 synthetic。layers 的 "1"、"2" 各放一个 MultiPolygon 坐标数组。每个多边形先外环再列孔洞，所有环首尾闭合。空层写 []。只接受上游已核实拓扑有效、同参考网连通、已扣除负片与挖空的落铜面。禁止用铺铜轮廓或悬浮孤岛替代。无法核实就报证据不足，不能擅自填 true。
- 从制造文件提取时先以焊盘和过孔匹配网表，核对漏配、混网和断开，再提取与参考网连通的多边形。本工具不解析原始 Gerber，也不会自动证明连通。可在本地生成下面的合成输入查看格式。

```bash
python -B kit/tools/module_drill.py make exercise --seed 411
python -B kit/scripts/reference_audit.py --traces exercise/traces.json --ground exercise/ground.json --net SENSE --max-total-gap-mm 0.25 --json-out copper.json
```

预算由项目给出。可重复 --net，多网各自累计。没有批准的限值就省略 --max-total-gap-mm，仅量测。用中心线与对层铜多边形求交，扣孔洞，共线边界保守记作缺口。按 gaps 的 index 和 xy_mil 定位缺口，比较总长、累计缺口 gap_mm、覆盖率 coverage_pct 和单条直线内最大缺口 longest_segment_gap_mm。最后一项不跨折点合并。不得用平均覆盖率掩盖单个网络超限。

退出码 0 只表示 REVIEW，1 表示有网超限，2 表示证据或文件错误。再核实线宽范围的覆盖、换层返回、参考网连续性、过孔、真实电流路径和原生 DRC。未验项保留。不能据此直接写板或放行。
