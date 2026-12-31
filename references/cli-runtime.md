# CLI 运行要点与 Source API 规范（唯一 EDA 通道）

EDA 仅用嘉立创专业版（lceda-pro）或 EasyEDA Pro（easyeda-pro）内置 CLI。不可用时报 BLOCKED，不改环境，不使用网关、Bridge、Node.js 或扩展。

## 目录

1. [调用方式与探测顺序](#1-调用方式与探测顺序)
2. [渐进式 doc 文档查询纪律](#2-渐进式-doc-文档查询纪律)
3. [Source API 优先与等待栅栏](#3-source-api-优先与等待栅栏)
4. [会话管理、运行模式与返回信封](#4-会话管理运行模式与返回信封)
5. [超时、分批与实测避坑](#5-超时分批与实测避坑)
6. [强制拦截红线](#6-强制拦截红线)

---

## 1. 调用方式与探测顺序

所有连 EDA 的脚本统一经 `scripts/cli_client.py` 调用内置 CLI。

```bash
python $S/scripts/cli_client.py health                     # doctor 探活 + 选会话
python $S/scripts/cli_client.py exec code.js --out r.json  # 位置参数传 JS 文件（无 --code-file 标志，内部自动走 --code-file 防截断）
python $S/scripts/cli_client.py save                       # 保存当前原理图 + PCB
```

`cli_client.find_cli()` 探测顺序：

1. 环境变量 `JLCEDA_CLI`（绝对路径，最优先；Windows 若客户端装在自定义盘符目录，可先在 PowerShell 查运行进程 `(Get-Process lceda-pro).Path` 后赋给 `JLCEDA_CLI`）；
2. `PATH` 中的 `lceda-pro`（国内版）或 `easyeda-pro`（国际版）；
3. 常见安装路径（如 macOS `.app` 内部主程序——macOS 无注册表且非交互 shell 不读 alias，按绝对路径调用最稳）。

- **版本门槛**：桌面客户端 ≥ `4.1.70` 才支持 CLI（浏览器版无 CLI）；标准版 6.x 无 CLI。国内版与国际版共享相同 CLI/API/文件格式，同一任务不得混用两套版本。
- **宿主环境变量清理**：Electron 类 AI 客户端常注入 `ELECTRON_RUN_AS_NODE` / `NODE_OPTIONS`，会导致 EDA 主程序被当成纯 Node 运行报错；`cli_client._clean_env()` 会在每次调用前自动清除这两个变量。
- **macOS 沙盒注意**：CLI 与桌面客户端之间走本机 IPC 端口，受沙盒阻拦时会无法连通；仅对真正调用 CLI 的单条命令放开沙盒，Python 离线处理保持沙盒内运行。

## 2. 渐进式 `doc` 文档查询纪律

**永远以本机已安装客户端的 `--help` 与 `doc` 输出为唯一权威**，不要凭记忆或旧文档硬写 API 签名（客户端升级后命令、参数与文件格式字段都会变化，详见 BR-05）：

```bash
"$CLI" --help
"$CLI" doc api --search Source                                     # 1. 先按英文关键词搜（轻量）
"$CLI" doc api PCB_PrimitivePour                                   # 2. 查单个类的方法列表（或 --class-name）
"$CLI" doc api PCB_PrimitivePour create                            # 3. 查具体方法完整签名与示例（双位置参数或 --class-name/--method-name）
"$CLI" doc format --class-name TMSchComponent                      # 4. 查设计文件格式字段
```

- **严禁裸跑全量命名空间**：不带过滤参数的 `doc api`（700+ 条、~62KB）或 `doc format`（~67KB）会瞬间撑爆上下文；严禁直接把全量输出灌进对话。
- `--search` 与 `--class-name` / `--method-name` 互斥，不要混用；已查到的精简结果在本轮复用，升级客户端后重查。
- 若生成或修改了 `.esch2` / `.epcb2` / `.epan2` 整文件流，写盘后用 `format validate --file <path>` 校验，且**必须检查内层 `value.ok`**（外层 `ok:true` 仅代表校验命令跑完）。

### 多板离线副本的回读

- 复制本地工程后，项目 UUID 可能改变。核实 headless、离线路径、当前项目和目标文档 UUID。新会话刚返回时 openDocument 可能给出空页签，等待后再打开，不能把空串传给就绪检查。
- 页签切换后即使文档 UUID 对，器件 API 仍可能短暂返回上一块 PCB。检查位号、唯一 ID、数量与当前板源文件，等待一致后再采集。pcb_Net.getNetlist() 可能返回多板数组，按器件身份选板。串行切换同一会话的文档。
- 原理图尚未加载时 DRC 可能没有跨文档比较。先获取对应页和原理图网表，再回到 PCB 跑最终 DRC。遇到引脚网名相同但提示 Import Changes 时，按稳定的 Unique ID 逐件核对位号、封装、装配字段与 Channel ID。删件可能引起后续通道编号变化，不能按固定偏移量全局改号。
- 原始记录的空载荷是删除记录。按类型和 ID 回放，统计有效对象。符号脚定位用实际针脚及至少一个已接通的已知器件核准旋转、镜像和原点，避免把页面坐标与 PCB 坐标当成同一种变换。

## 3. Source API 优先与等待栅栏

### 3.1 何时用 Source API vs 画布 API
- **原理图读写优先 `SCH_Source*`（v4.1.83+）**：直接读写工程源数据，无需切换打开目标页签，速度远快于画布 API。每次调用必须显式传入三元组 `{ projectId, schematicName, pageName }`（从 `dmt_Project` / `dmt_Schematic` 读取，不要猜测）。
- **PCB / DMT Source 当前仍为 alpha**：`PCB_SourcePrimitiveComponent` 等可能缺少公开文档方法，默认走稳定的画布 `PCB_Primitive*` API（使用前须 `typeof` 检查）。
- **检查内层 `ok`**：Source 方法返回 `{ ok: true, value }` 或 `{ ok: false, error }`；JS 内部必须检查内层 `ok` 并在失败时 `throw`，避免业务失败伪装成外层成功。

### 3.2 写入后必须等待对应栅栏（Barrier）
Source 写入返回仅代表变更进入持久化队列，**不代表已落盘或已刷新网表/DRC**，禁止用固定 `sleep` 盲等：

| 后续动作需要 | 必须调用的等待栅栏 | 说明 |
|---|---|---|
| 读磁盘 `.eprj3` / 关闭或切换会话 / 交接给其他进程 | `eda.sch_SourceDocument.waitForPersistReady({ projectId })` | 文件夹工程生效；云端工程返回 `notApplicable:true` 视为成功（v4.1.106+） |
| 读网表、跑 ERC/DRC、区域查询、鼠线刷新 | `eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 })` | 仅在原理图编辑器激活时可用（v4.1.118+）；不可用时返回 `ok:false, timeout:false` |
| 创建/重命名/切换工程后读工程树 | `eda.dmt_Project.waitForReady(projectUuid, 60000)` | 防止读到旧工程树（v4.1.79+） |
| 打开新文档页签后操作画布 | `eda.dmt_EditorControl.waitForDocumentReady(tabId, 60000)` | 惰性页签未激活前不会加载 |

- 刚写完需立即复核源数据时，优先用 Source 的 `get` / `SCH_SourcePin.getGeometry`；不要在 `properties` 中传入保留键（`Symbol`、`Device`、`Footprint`、`Unique ID`），会被 `PARAM_INVALID` 拒绝。

## 4. 会话管理、运行模式与返回信封

- **探活与模式**：`doctor` 检查 `connected` 与 `versionMatch`（不匹配时要求重启或升级客户端）；`mode query` 查看 `ONLINE` / `HALF_OFFLINE` / `OFFLINE`（离线模式不可假设云端库可用）。
- **会话所有权与多窗口防误写**：`session list` 列出所有窗口；`cli_client` 默认优先选择 `origin=user` 会话（可用 `JLCEDA_SESSION` 指定）。多窗口同时打开兄弟参考板与目标板时，写操作前必须核对 `projectId` / 文档 ID 与板名，**严禁把参考板窗口误当编辑目标**；**严禁关闭、abort 用户自开会话**；脚本自己 `open` 出来的会话结束后用 `session close --session <id> --destroy` 清理；无明确指令严禁调用 `stop`。
- **返回信封与脚本写法**：CLI 将 `--code-file` 代码自动包裹在 `async` 函数体内执行，**直接写顶层 `await` + `return { ... };`**（不要外包无 `return` 的 `(async () => { ... })()`，否则外层返回 `undefined`）。CLI 返回 `{ ok, value, logs, durationMs }`；`ok:false` 抛 `BridgeError`，`ok:true` 但 `value` 为 `None`/`undefined` 也按通道异常 `BLOCKED`，绝不把缺失结果当作零错误继续放行。
- **文件系统写范围**：`sys_FileSystem` 仅允许写入 `getProjectsPaths()` 返回的工程根目录下，所有传给 JS 的路径统一用正斜杠 `/`。

## 5. 超时、分批与实测避坑

- **超时与大脚本**：`cli_client.execute(timeout=900)` 映射为 `--timeout` 毫秒（上限 86400000ms），且一律经 `--code-file` 传入避免 Windows ~32KB 命令行上限。超时后 CLI 不中断正在运行的 JS，切勿盲目重放有副作用的写操作。
- **分批上限（BR-03）**：单次 `invoke` 写入保持器件 ≤12、导线 ≤15（`cli_client.chunks`）；每轮写入结尾执行 `save` 并回读计数对账（ST-01）。
- **4.1.128 实测必避坑（详见 `data/known-pitfalls.json`）**：
  - **SC-01**：`sch_SourcePrimitiveComponent.update({x, y})` 会清空器件的 `Device`/`Footprint` 绑定 → 移动普通器件优先用画布 `eda.sch_PrimitiveComponent.modify(id, {x, y})`（实测完好保留封装与 BOM）或 Source `remove` + `add`；移动/旋转 `netflag`（电源/GND 符号）须走 `prim.toAsync() → setState_Rotation()/setState_X() → await prim.done()`。
  - **SC-02**：`sch_SourcePrimitiveComponent.add({name})` 传泛名可能命中纯符号 → 先查精确完整 MPN 或立创 C 编号，放完强制复核封装非空。
  - **SC-03**：`sch_SourcePrimitiveWire.add` 不自动吸附/合并已有导线，**同一 T 型节点分次 add 即使端点 100% 重合也互不连通** → 同节点所有分支拼成嵌套 4 元段数组 `[[x1,y1,x2,y2],...]` 单次写入，写完等 barrier 并跑三参 ERC。
  - **SC-05**：`sch_PrimitiveWire.getAll()` 的 `line` 为独立 4 元线段序列 `[x1,y1,x2,y2, x3,y3,x4,y4,...]`（非首尾连续折线）；电源/GND 符号须用 BBox 物理朝向而非硬编码 `rotation==0`。
  - **SC-06**：删建原理图无名导线会生成新 `$1Nxxxxx` 自动网名（原理图 ERC=0 但 PCB 报 `Netlist Error`）→ 关联 PCB 改线后必跑 PCB `drc_check.py` 核对网表一致。
  - **SC-07**：`sch_PrimitiveWire.create(pts, net)` 仅主干传一次 `net`（已有 netflag 时不传），避免 `ONENETNAME`/`FLAGTONET`；三参 `sch_Drc.check` 须在独立一次 eval 或 `save()` 后执行，避免读到改图前缓存。
  - **SC-08**：`sch_PrimitiveComponent.createNetFlag` 方向须以 `schematic_aesthetics_guard.py` 实测为准；查原理图图元 BBox 用 `eda.sch_Primitive.getPrimitivesBBox([id])`。
  - **SC-09**：`SCH_SourcePrimitiveComponent.replace` 在新旧器件 BBox 差异 >5% 时报 `REPLACE_REJECTED`，跨封装替换须走 `remove + add`；画布 `createNetFlag` 传 `'GND'` 会挂起，须传 `'Ground'` 或走 Source `addNetFlag`。
  - **SC-10**：原理图整块搬移须走**两阶段隔离暂存**（导线先移至互不相交暂存槽再搬器件后归位，防原地移线触发 EDA 自动合线串网）；`setState_Line` 必须传取整后的嵌套 4 元段数组 `[[x1,y1,x2,y2],...]` 并保 `net`；导线 `Name` 标签须用 `toAsync() → setState_X/Y → done()` 同步移位；零长线 `[x,y,x,y]` 改为网络旗外移 10 单位补短线。
  - **SC-11**：关联 PCB 同步原理图 `$1N` 自动网名重编号时，除 `importChanges(undefined, true)` 与更新 `Line`/`Via`/`Arc` 外，须同步更新 `pcb_PrimitiveFill.getAll()` 中挂旧网名的泪滴/填充区，防大量 `Clearance/Connection Error`。
  - **SC-12..15**：大批量删图元优先 `sch_Source*.remove`（画布循环 `delete` 易阻塞 900s，且建议传 `--timeout 60~120`）；`lib_Device.getByLcscIds()` 返回对象用于 `sch_SourcePrimitiveComponent.add`（勿直接喂画布 `create`）；`sys_FileSystem.getProjectsPaths()` 在 ONLINE 模式必报错须 `try/catch`；独立 `_NETLABEL_` 不会被 `sch_PrimitiveAttribute.getAll()` 返回，`schematic_aesthetics_guard.py` 已自动从 `getDocumentFile()` 拦截空/孤立网络标签并用 `removeNetLabel` 清理。
  - **SC-16 / SC-17**：多 PCB 工程中 `pcb_Net.getNetlist()` 返回所有已打开 PCB 页签的网表数组，必须按画布器件位号集匹配当前板防串板；调用 `importChanges(undefined, true)` 前必须先跑 `scripts/sch_pcb_sync_guard.py`（旧板改版可传 `--baseline-erc` 过滤历史 NC 脚）确认原理图无新增悬空 ERC（防反向清空 PCB 正常网络）并核对器件/封装/Value/MPN/C 编号/BOM/引脚网络全维度只读 Diff。
  - **SC-18**：画布 `sch_PrimitiveWire.create` 拒斜线（`dx!=0 && dy!=0`）、共线重叠与 `<10mil` 短段（给既有无名导线补挂网名优先 `createNetPort('BI', net, x, y, 0)`）；修改器件 `addIntoBom`/`otherProperty` 须走 `c.toAsync() → setState_AddIntoBom()/setState_OtherProperty() → await c.done()` 避开 `modify` 的 `cmdKey` 解构异常。
  - **PC-04**：重建铺铜接口为 `eda.pcb_PrimitivePour.rebuildAllCopperRegions()`，其返回值含 100KB+ `complexPolygon` 数组，JS 中严禁直接 `return` 原始返回值（仅返回数量/布尔）。
  - **PC-05**：删锁定铜线前须先 `pcb_PrimitiveLine.modify(id, { primitiveLock: false })`；同网同层同宽共线 `create` 会被 EDA 自动合并，多轮改线删段前必重读坐标并在每轮结尾跑 `drc_check.py`。
  - **PC-07**：`pcb_PrimitivePour.create(..., preserveSilos=false, ...)` 去孤岛时可能剥离密线口袋内的孤立缝合地孔并引发 DRC `Connection Error`；每次铺铜重建后必须立刻跑 `drc_check.py` 闭环确认。
  - **PC-08**：原生 DRC 不检同层器件全包络重叠与板框越界 → 布局前后必跑 `pcb_routing_guard.py check-overlaps`（已联动进 `check-placement` 与 `audit-all`）。
  - **BR-04 / PC-09**：`pcb_Document.autoRouting()` / `startAutoRouting()` 破坏分区、割裂参考地且有 900s 卡死风险 → 本 skill 永久禁止调用自动布线（`cli_client.py` 静态拦截），所有 PCB 必须全手动布线。
  - **PC-10**：4.1.128 中先建走线后建过孔会导致增量 DRC 连通图未缝合既有底层线，引发跨层信号网报假 `Connection Error` → 必须先建全部过孔再建连接线段（或重建底层线）→ `rebuildAllCopperRegions()` → `save()`。
  - **PC-11**：4.1.128 `Connection Error` 按 MST 飞线双端点输出（会把已通底层的参考地孔一并列出），且密板顶层十字花铺铜难连入被围挡 SMD `GND` 焊盘 → 主动为孤立 SMD `GND` 焊盘就近打地孔直下底层地平面，排障切勿误删正常地孔。
  - **PC-12 / PC-13**：旧板增量改版（轨道 B）须先 `snapshot-board` 冻原板基线，新/移器件同时避开固定器件 BBox 与冻结 Top 铜线，清理搬家网络须同步删 `Line+Via+Fill(泪滴)+Arc` 四件套，并跑 `verify-frozen` 证明未改动核心区 100% 未动；离线读取 `board.json` 做避障/净距预检须读真实字段 `line['w']`、`via['dia']` 并纳入 `Fill/Region/Arc/Polyline` 铜块障碍。
  - **SC-20 / PC-17**：`sch_SourcePrimitiveComponent` 无 `getAll()` 且 `updateAttribute` 不改网名，仅切换电源/地网络旗网名时用 `get` 核对坐标后原位 `removeNetFlag + addNetFlag`（零 `$1N` 漂移）；PCB 搬移旋转器件后布线前须回读 `pcb_PrimitivePad.getAll()` 核实焊盘绝对坐标，建孔按 `pcb_PrimitiveVia.create(net, x, y, holeDiameter, diameter)` 孔径在前；焊盘改回 `GND` 或器件迁出后须同步清理原位失效 `PROHIBIT COPPER` 禁铺区再重铺铜。
  - **PC-18**：审查禁铺区须按第一性原理（电压/IPC-2221 间隙、PPTC 主散热路径、木桶耐压与天线形态）逐块独立裁决，不得盲从旧工程锁定块（低压 PPTC、孤立端接洞、外接 IPEX 屏蔽模组本体、一体成型电感与过高速线背靠背磁件均应正常铺地）；同批对外隔离变压器须全数对称设双层 `MULTI` `NO_POURS([7])` 中带禁铺并先清中带误打纯缝合孔；密线双层板采用“两轮跳板缝合地孔”+ 制造层逐孔双面落铜实测验真（0 单面废孔）。
  - **PC-19**：跨封装换件优先复用工程库同款（`lib_Device.search(..., projectId)`）按引脚偏移与 `mirror/rotation` 原位 `remove(withWires:false)+add`，回读引脚与三参 ERC 零悬空后再 `importChanges`；写 PCB 脚本前核验文档 UUID（不符则先 `openDocument(uuid)+waitForDocumentReady` 激活再二次校验）；重布新线前按点到线段真实距离分同层 SMD/多层 TH 焊盘离线验算，落线重铺后必跑 `drc_check` + `check-routing --only-nets`（防衔接点 45° 锐角）+ `verify-frozen` 闭环。
  - **SC-21 / SC-22 / SC-23**：多页大工程全原理图离线审计（悬空网络标识/标签、全板 BOM 核算）显式切至目标主原理图页并核验 `docInfo` 后调 `eda.sys_FileManager.getSchematicFile()` 一次性导出 `.epru` 包离线解析（防多板 `getAllSchematicPagesInfo()[0]` 串板与 `getProjectFile()` 超 8MB 失败）；批量换料走 `remove(withWires:false)+add` 后，按页 `openDocument` + `waitForAllDocsConsistent` + 画布 `sch_PrimitiveComponent.modify(newId, { uniqueId: oldUid })` 100% 还原原 `Unique ID` 保 PCB 映射不断，短补线走画布 `sch_PrimitiveWire.create` 自动吸附合网（`SCH_SourcePin.getGeometry` 参数须传 `primitiveId`）；批量打空脚 NC 标记不用画布 `setState_NoConnected`，须取画布真实 `pinId` 后调 `eda.sch_SourcePin.setNoConnect` 落盘。
  - **PC-20 / PC-21**：跨封装变更先将新焊盘离线叠加 `board.json` 仿真防 2 层定制 BGA 新增 NC 球撞线，按“0 改焊盘→标准化→跨封装”三段同步并 DRC=0 收口；冲突区 ±150~200 mil 裁剪后离线全障碍校验（含防 `VIA_IN_SMD_PAD` 与截短残桩），共线老过孔优先沿原 45° 线滑移。
  - **SC-24 / BR-07**：同符号跨封装换料走 `remove(withWires:false)+add` 还原 `Unique ID` 并回读封装验真；合法 NC 置 `Value="NC(DNP)"`+`addIntoBom=false` 并用 `--filter-cpl-by-bom` 清洗 CPL；ZIP 导出严禁 `file.text()`（走 `arrayBuffer()`+Base64+`testzip()`），大板拆段短平快 `exec`，超时先只读探针回读再续跑。
  - **PC-22..24 / BR-08**：改焊盘阻焊扩展必须传嵌套 `{ solderMaskAndPasteMaskExpansion: { topSolderMask, bottomSolderMask } }` 且勿回传 `-3937` 锡膏哨兵值并回读验真（`pcb_PrimitiveLine` 坐标精确 getter 为 `getState_StartX/StartY/EndX/EndY`）；提宽 `4mil` 线回调 DRC 按 `(net, layer, drc.x*10, drc.y*10)` 匹配实时线段；移孔须保外铜环距同网焊盘 `≥4.5mil`（防 `pad2pad`）并重铺 DRC 查静态 `Fill Region`（`getState_ComplexPolygon().getSource()`）/脱焊；系统盘满（0 MB）会致 `pcb_Drc.check` 返回 `undefined`，重启客户端后先 `openDocument`+`waitForDocumentReady` 激活目标板。
  - **SC-25 / PC-25（4.1.140 实测）**：`dmt_Project.createProject()` 不初始化任何文档，须先 `openProject(uuid)` + `waitForReady()` 再**无参调用 `eda.dmt_Board.createBoard()`** 一键生成关联原理图（自带 P1 页）与 PCB（勿向 `createSchematic(boardName)` 传入不存在的 Board 名）；大批量删原理图导线可直接传 ID 数组调 `eda.sch_PrimitiveWire.delete(idArray)` 并回读 `getAll().length===0` 断言；`sch_builder.py route-connections` 已内置全局栅格异网归属表（防密脚左右电源/地旗弯折撞击相邻 10 格异网引脚）与竖直标签自动水平折出（保 `0°` 朝向）；`pcb_router.py` 已修复多边形源数组含 `'L'` 命令符致禁铺区错位封板 Bug，`pcb_routing_guard.py` 已采实心 `Fill` bbox 并在 `DANGLING_STUB` 中豁免接进同网实心 `Fill`（如 PCB 天线铜皮）的有效端点。

## 6. 强制拦截红线

`cli_client.guard()` 在发送 JS 前静态扫描并阻断：

- **下单接口（永久禁止）**：`placePcbOrder` / `placeSmtComponentsOrder` / `placeComponentsOrder` —— 会真实开订单页。
- **自动布线接口（永久禁止，PC-09）**：`autoRouting` / `startAutoRouting` —— 必须按分区与短直正交+45°短切角规范全手动布线。
- **卡死导出接口（BR-06 默认禁止）**：`getPdfFile` / `getSvgFile` / `getPngFile` / `getDxfFile` / `getExportDocumentFile` —— 实测可致 EDA 失联，确需图像/PDF 请用户在界面手动导出或使用 `render-svg` 离线预览。
