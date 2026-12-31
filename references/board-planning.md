# 从整板网络到局部重排

## 选入口

- 只需识别模块和安排顺序，使用 --survey-roles。允许盘点已有布线的整板。
- 用户给出可移动范围，或要求固定布局只处理未布网，使用含 windows 的规划任务。脚本在内存中试放并重排本轮候选。不能拆除工程原有线、孔或铜。
- 已指定精确姿态清单或需要整体旋转的刚体，沿用 layout_trials.py。不得把彼此有机械联动的器件拆成独立窗口。

## 先盘点

```bash
python -B kit/scripts/board_planner.py --board board.json --survey-roles roles.json --json-out survey.json
```

board.json 用 pcb_mil，含 pad_centers、tracks、via_centers 和存在的其他铜图元。每脚须有 ref、pad_number、net、x、y 和层。无网脚列入 open_pins。roles.json 是网名到 ordinary、power、return、noisy、sensitive 或 special 的映射。没有证据时用空对象 {} 只做初查，不能把剩余网批量声明为普通网。

1. 逐项看 survey 的 queue 与 nets。resolve 需要补证或处理冲突，critical 需要专项规划，power_return 要与供电回路一起审查。优先核对这些网的真实功能、回流路径和通道。has_copper 在所有类别都有效，已有图元不代表已连通。existing 和 other_topology 另审。
2. modules 按已确认的普通双端网形成候选连接链。只跨两脚 R、FB、L、F 合并，不能跨芯片或连接器推断内部连通。series 是串件候选，anchors 为边界。串件两端仍然是独立网络。检查真实用途，偏置、反馈、滤波、分压等不可仅按位号定性。专项网经串件改名也会触发复核。模块划分不会授予移件权限。
3. ordinary 按同层两端连线投影的交叉数从多到少排序，同分先看跨度大的网。这是全板普通网的建议顺序。选取争用同一通道的少量网联合试走。进入本批后，优先处理长度上限减去两端直线距离所得余量最小的网。余量相同时先处理跨层网。每批完成后重新取同版快照并盘点，不能把旧方案重复叠加。

## 自动试放

```bash
python -B kit/scripts/board_planner.py --board board.json --job job.json --intent intent.json --json-out plan.json
```

只支持已核实的两层矩形板、直线铜、可靠封装包络及本体、唯一焊盘出口。每批 1–8 个同级普通未布双端贴片网。job.json 沿用 nets、width_mil、clearance_mil、grid_mil、via_dia_mil、via_drill_mil。intent 保留 rectangular_two_layer、roles、loops、limits、screen_mil、envelope_gap_mil、cuts，用 windows 替代 groups。下例只是任务的一部分。

```json
{"windows":{"R1":{"dx":[0,0],"dy":[-80,80],"angles":[0]},"R2":{"dx":[0,0],"dy":[-80,80],"angles":[0,180]}}}
```

- 所有器件固定时写 "windows":{}。每个列出的器件都要确认未锁定、全部脚都在本批内、无需联动附件。最多 8 件。位移区间以 mil 表示且须包含 0，角度是相对原位的正交增量，正 90° 把 +x 转向 +y。每轴最多 17 个网格点，每件 2–100 个姿态。
- 从串件开始逐件扩展。先排掉碰撞，再看长度下界、出口朝向和曼哈顿距离。每步保留最多 8 个组合，最后连同原位最多实际试走 6 种。considered 表示搜索中展开的局部姿态次数。trials 才是进入终审的组合。该方法会漏掉需要多步配合的解，无解时复核可动范围、刚体关系及走线通道。
- 检查 selected 对应的 moves 和 attempts。编号 0 是原位，可正常胜出。先淘汰未通、超逐网预算、禁区、出口、净距及截面不足的方案，再依次比过孔、底层长度、最差截面余量、段数、总长和位姿改变。原位可行才提供逐网 delta。other_ordinary 是本批之外仍待安排的普通网。

## 局部重排和回退

第一次 failed 中有未接通或超预算的网时，根据求解器报告及端点连线投影寻找与之冲突的本批线。按网名顺序最多试 3 个可能阻挡者，每次只撤回一条候选网及失败网自身的候选铜。把 kept 对应的本批线和孔原样作为障碍，先布失败网，后布 removed 指定的阻挡者。每次从同一个初始方案重试。

检查新的完整批次。若另一网变差超过预算，或任何硬约束不满足，丢弃该次几何。所有姿态均失败时报告只留过程证据，不输出 candidate。未找到本批冲突或只有截面不足时，转查布局和通道。不能用拆除原板线路、缩小间距、增加未批准的过孔或放宽长度上限来获得结果。

退出码 0 对应 REVIEW，1 对应 BLOCK，2 表示输入或文件错误。报告保留在项目受控目录。验收者用相同输入换输出名重算，复核逐网路径、回流、机械关系、原生 DRC、飞线和实际落铜。未完成这些步骤前不能直接写板或放行。

本地生成合成练习可用 `python -B kit/tools/planner_drill.py make exercise --seed 511`。改用 512 可检查重排后另一网超限。验收者独立运行同一种子的 grade，对照两次实际命令和答案。
