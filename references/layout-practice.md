# 一件多姿态试排和原理图样板

## 两层矩形板局部返工

用在准备布线时。选择**一个**希望移动的器件，冻结其它器件、线、孔及板框。先在原理图上标出供电、负载、返回、敏感和干扰网络。电源、开关节点、差分、时钟、射频及采样等关键网留给专项流程。对角色不清的网先查器件资料。不能为过关把它填成普通网。

1. 在项目内复制同版只读快照，保持坐标系和完整障碍。board.json 沿用 route_trials 的 pcb_mil，含 board_bbox、components、pad_centers、tracks、via_centers、holes 和 prohibit_regions。只接受确认过的两层矩形板、直线和简单孔。已有覆铜、复杂板框或未支持的图元转专项复核，禁止删掉图元再跑。
2. 从封装和工程核实补全数据。每件要有 ref、layer、bbox（包含全部焊盘的包络）、body_bbox（核实的全层禁过线矩形）。移动件还要有明确的 locked=false、旋转原点 x/y 和 rotation。不能把丝印框当作本体。焊盘须有 ref、pad_number、net、层、中心、原始宽高和 rotation。目标脚须有唯一端头朝向，用板坐标 exit_dir 或由双焊盘轴推断。所有移动脚都要纳入，每网另一端固定且无现存目标铜。随件移动的特殊禁区、附属件或联动约束需要另审。
3. job.json 给同级普通网 nets 和 width_mil、clearance_mil、grid_mil、via_dia_mil、via_drill_mil。把已核准的位移、角度、逐网预算、角色和回路写到 intent.json。先测原位，再选面向对端的旋转和沿瓶颈两侧的小步平移。只试已授权的坐标。下例仅供合成练习。

```json
{
  "rectangular_two_layer":true,"ref":"R1",
  "poses":[[0,0,0],[0,-80,180],[0,-80,0]],
  "roles":{"AUX_IN":"ordinary","AUX_OUT":"ordinary","SW":"noisy","FB":"sensitive"},
  "loops":[{"power":["J1.2","U1.2"],"return":["U1.3","J1.3"]}],
  "limits":{"AUX_IN":{"length_mm":7.3,"vias":0,"bottom_mm":0},"AUX_OUT":{"length_mm":7.3,"vias":0,"bottom_mm":0}},
  "screen_mil":10,"envelope_gap_mil":8
}
```

- poses 为 2–12 组相对原位的 [dx,dy,角度增量]。单位 mil、度。正 90° 把 +x 转成 +y，禁止翻面。网格最多五十万格。器件包络按双面投影保守排除，可能淘汰实际能装的方案。
- roles 可补 power、return、noisy、sensitive、special。仅靠网名可能漏判或误判。loops 只校验声明的两器件供电和返回脚对，空数组记未知。多级滤波、分流、多电源和真实电流路径另画回路图，回到铺铜后核实。
- screen_mil 用于已有干扰源与敏感直线的 XY 投影筛查。负间距表示投影重叠。跨层要另查层叠、参考铜和实际耦合。没有命中仍需核对未分类网。envelope_gap_mil 用于移动件包络。两者均由项目给出。

```bash
python -B kit/scripts/layout_trials.py --board board.json --job job.json --intent intent.json --json-out layout.json
python -B kit/scripts/layout_trials.py --replay layout.json.case.json
```

先排除撞件、孔、禁区和原铜，再逐姿态调用普通网试排。检查端头侧出、本体、线孔净距和逐网预算。除泪滴建议外的路由告警在此保守淘汰。过关方案依次比较总过孔、底层长度、段数、平面总长、平移及旋转量，适用于优先保留底层空间的任务。长度沿铜中心线算至焊盘中心，按 0.0001 mm 记录，不包括换层垂直长度。按此精度比较预算。

检查 selected、逐网 delta 和 electrical。原位无可用方案就没有差量。即便胜出仍须核对所有变差项和警告，工程目标与上述顺序不符时由主设计者复选。0 REVIEW 只可送审，1 BLOCK 表示在给定集合内没找到，2 表示输入或文件错误。全部淘汰先读每项 reason，重新检查布局、出口与障碍。不能缩间距、挪冻结件或覆盖原板。批准后仍须独立复查机械约束、铺铜回流、飞线、网表和原生 DRC。

有淘汰项时自动生成同名 .case.json，内含原始几何和预期结果。只保存在项目受控目录，严禁上传或收入共享技能。回放发现变化退出 1。MATCH 也可能复现原有错误。修复时先独立核定期望，再提取匿名最小反例加入回归，不能直接拿程序输出更新验收标准。

可用 `python -B kit/tools/layout_drill.py make exercise --seed 311` 生成完整练习输入。奇偶数改变引脚方向，313 用于无解练习。独立执行模型只看题面和运行脚本，验收者在外部用同一种子执行 grade 替代 make，并核对命令执行记录。

## 原理图样板和目视检查

双通道串件，保持芯片和接口的真实脚序。四个局部网分开，两个电阻方向不同。按相向引脚摆齐后应读成下图。

```text
U1.3 ─── SRC_A ─── 1 [ R1 ] 2 ─── OUT_A ─── J1.1
U1.4 ─── SRC_B ─── 2 [ R2 ] 1 ─── OUT_B ─── J1.2
```

```bash
python -B kit/scripts/sch_builder.py route-connections --pins kit/assets/two-lanes.pins.json --connections kit/assets/two-lanes.conn.json --expected kit/assets/two-lanes.batch.json --json-out sample.json
python -B kit/scripts/schematic_aesthetics_guard.py --input kit/assets/two-lanes.page.json --json-out sample-view.json
```

几何参考页只含符号包络和线段。按此样板应有四段水平直连、零交叉和零碎折。若第二路接到 R2.1 输入，先核对锚点再重排，不能为对齐而改设计。真实页另查文字和边框。

|视图|检查方式|退回条件|
|---|---|---|
|整页|从源到接口逐路指读，再从接收脚反查|跨区跳线、方向难辨或重复通道混网|
|模块|对照主件脚序，标明本地分支和回到哪个脚|串件被同名网短接，四向交点含糊|
|放大|查看位号、值、引脚号、极性和跨页标签|遮挡、假连接、挪动后标签脱锚|
|保存重开|对照独立意图、修改前网表及原生 ERC|纯排版出现任何未经允许的脚网变化|

遇到反常结果先检索既有经验。例如运行 `python -B kit/scripts/experience_match.py "采样线回流缺口"`。还可查询“原理图空网”“美化后网表变化”。按证据复核本板。

