# 离线小任务，按输入直接执行

只做任务单指定的分支。输入名以实际文件为准。下文假设技能在 kit 目录。先看题面、必要输入和本页，通常无需列目录、读源码或找全套手册。缺参数先查相应子命令 --help。原始快照只读，新一轮输出换文件名。这里不连接 EDA，不用 --apply。

已有符合[续做与复核](design-run.md)的 task.json 时，运行 python -B kit/scripts/design_run.py 包目录。可对电路、接线、同步、布局布线或实际铜面单独续做。需要单项工具时按下列分支操作。

## 原理图模块、逐脚核验和上下电时序

有 intent、sch、pcb、states 四份输入时用这条命令。先读题面和本节，无需先遍历目录或读源码。

```bash
python -B kit/scripts/schematic_modules.py --intent intent.json --sch sch.json --pcb pcb.json --states states.json --json-out report.json --batch-out batch.json
```

batch 来自独立意图。先看 status 和全部 issues。按 where 汇总 PIN_NET、NC_CONNECTED 的 side、actual 和 expected，另看 SCH_PCB_DIFF。双侧一样也可能都错。按 calculations.模块ID.results 查 stock_ohm、injection_ma 等。缺模型或时间时留空，不填零。按 timing[].id 找 delay_us。1 BLOCK 代表存在冲突，2 NEEDS_EVIDENCE 或输入错误，先看是否已生成报告。0 REVIEW 也不直接写板。备选值不等于已换料。

## 手册线索和电气复核

有 sources、chips、rules 时先做这一项。只有板和特性卡时，先运行 `python -B kit/scripts/electrical_review.py --discover --board board.json --chips chips.json --json-out discovery.json` 找候选，不按距离直接认定用途。资料页内的行号从 1 开始，8:1 表示第 8 页提供文本中的第 1 行。不能把电容值、示例值、项目预算换算成原厂布线距离。

```bash
python -B kit/scripts/electrical_review.py --sources sources.json --extract --json-out clues.json
python -B kit/scripts/electrical_review.py --board board.json --chips chips.json --rules rules.json --sources sources.json --ground ground.json --json-out report.json
```

读 clues 的 sources.位号.lines 下对应条目的 modal、numbers。复核报告看 status、issues[].code、measurements.任务ID.legs 中的 role、length_mm，按 reference.nets.网名.gap_mm 查缺口。reference 为 null 时没有可用缺口数值。未给铜区可省略 --ground。0 REVIEW 只可复核，1 BLOCK 有冲突，2 NEEDS_EVIDENCE 缺证据或输入无效。先核输出是否存在。后两种禁止放宽约束重试。所有结果均不证明实际电流、起振或可直接写板。

## 自动规划和局部重排，intent 带 windows 时走这里

有 windows 即用下列命令，空对象表示全固定。任务带数字后缀时四个文件名同时替换。

```bash
python -B kit/scripts/board_planner.py --board board.json --job job.json --intent intent.json --json-out plan.json
```

按 survey.modules 查 series 和 anchors，按 survey.queue 查 critical 等专项网。看选中编号 selected 和 moves。编号 0 也是有效选择。trials[].attempts 第一项的 order 是初始顺序，failed 的键是未过的网名。重试项的 kept 是保留线，removed 是撤回后重排的本批候选。检查最后一次逐网预算和 cuts。退出 1 仍有 BLOCK 报告，没有完整 candidate，禁止补造方案。REVIEW 仅可送审。两种状态均不直接写板。

## 多器件与单件布局，有 intent.json 时先看这里

有 groups 和 cuts 时用同一个布局命令，按原始分组顺序读 poses。在 cuts 下按截面名称取 slots（可容纳线数）、reserve（要求预留线数）和 spare（扣掉预留后还剩多少）。CAPACITY 表示通道余量不足。BLOCK 的 selected 为空，不能挑一个局部通过的组合。

核对只读快照 board、布线任务 job 和获准姿态 intent。运行下面第一行。只要有姿态或线路淘汰，就会在输出旁另存含原始输入的本地回放文件，留在项目内。此时再运行第二行。

```bash
python -B kit/scripts/layout_trials.py --board board.json --job job.json --intent intent.json --json-out layout.json
python -B kit/scripts/layout_trials.py --replay layout.json.case.json
```

读 selected 对应 trials 的 pose、metrics、warnings。ENVELOPE 表示包络碰撞。无 baseline 不报节省量。查看 electrical.proximity 的 nets、layers、xy_gap_mil。PIN_PAIRS_ONLY 只核了脚网，真实回流还要看铜。MATCH 只表示历史结果一致。BLOCK 保留原板，REVIEW 仅交离线候选。

## 重铺后对层参考铜复核

与布局独立运行，替换网名和累计缺口预算。多网重复 --net，未给预算时省略 --max-total-gap-mm。命令返回 1 表示已生成超限报告，不能放宽预算再跑。

```bash
python -B kit/scripts/reference_audit.py --traces traces.json --ground ground.json --net SENSE --max-total-gap-mm 0.25 --json-out copper.json
```

按 nets 下的目标网名读取 coverage_pct、gap_mm、gaps。仅对同一版本已核实连通的参考铜做直线中心线投影。覆盖完整也不能证明实际电流路径。不能跨版本套用或据此写板。

## 已放置的原理图

1. 在 pins.json 中逐个读 ref、pins[].number、x、y、dir。按电路意图确认两端和所有串件两侧网名，核实旋转方向，不能按脚号大小推断左右。相向只是排版依据，不能代替极性或真实脚位。
2. 独立写 batch.json，结构为 `{"CTRL":["U5.7","R6.2"],"CTRL_OUT":["R6.1","J4.8"]}`。另写 conn.json，结构为 `{"connect":[{"net":"CTRL","pins":["U5.7","R6.2"],"force_direct":true},{"net":"CTRL_OUT","pins":["R6.1","J4.8"],"force_direct":true}]}`。替换为真实网名和引脚。不要照抄示例或从已画结果倒推意图。
3. 运行下列命令。核状态、errors、warnings、每组 wires 的 pins、logical_net 和 kind。声明要直连的组应为 direct_route，核对无漏组、无额外组。结果是候选几何，不能代替落图后的网表和 ERC。复杂排版再看 design-practice.md。

```bash
python -B kit/scripts/sch_builder.py route-connections --pins pins.json --connections conn.json --expected batch.json --json-out sch.json
```

## 两层普通未布双端网

先核板、网名、端点、允许层和工艺。只适用于同级普通贴片双端网。若是差分、射频、开关环、关键采样、多端或已有铜，改用相应专项流程，不能裁剪原网来适配。先核焊盘端头和器件禁走区，数据不明确时参照 electrical-routing.md。试排不会写板。

```bash
python -B kit/scripts/route_trials.py --board board.json --job job.json --json-out trials.json
```

- 看摘要。只对比 state 为 REVIEW 的候选。same_geometry_as 表示重复。base_trial 为首个可复核候选，和原板是两个基准。
- 各网 delta_vs_base 的正数代表增加，负数代表减少。长度单位 mm。段数不等于拐角数。batch_track_gap_mil 仅量本批同层异网直线铜边，null 表示无可比对象。
- 按本轮目标和不可恶化项筛选，报受益和代价，保留 not_checked。禁止只凭单项、内层 PASS 或退出码放行。优先看摘要里的告警代码，必要时只读相应的 warnings 和 reason。

## 已有检查报告

先核版本和范围。整板和布线报告走下方命令。原理图报告改用 --sch-aesthetics 或 --netlist-verify。不要把 trials.json 当成实板检查。

```bash
python -B kit/scripts/repair_advisor.py --pcb-audit audit.json --json-out actions.json
```

退出 1 表示检出阻断，继续读 focus、unverified、summary 和 actions。退出 2 表示输入不足，先查真实报告。仅看一项可加 --max-items 1。若要全部 ID，必须核原始 reports 下相应检查的 violations、issues 及 gates，不能用截断菜单代替。确认锁定物不变，一次修一个原因，然后重取同版证据。
