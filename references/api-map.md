# 阶段 → eda.* 内置 CLI 接口速查

## 目录
- [接口速查表](#接口速查表)
- [永久禁用与默认拦截（红线）](#永久禁用与默认拦截红线)
- [高频写操作黄金 JS 范例](#高频写操作黄金-js-范例41128-实测顶层-await--return)

## 接口速查表

本表为常用 `eda.*` 接口速查，**唯一权威签名始终是本机客户端的渐进式 `doc api` 输出**（`"$CLI" doc api --search <词>` → `--class-name <类>` → `--method-name <方法>`），客户端升级后须按本机 `doc api` 复核，严禁依赖外部第三方字典或记忆硬写签名。

| 阶段 | 目的 | 常用接口 |
|---|---|---|
| 通用 | 当前文档/工程 | `dmt_SelectControl.getCurrentDocumentInfo()`、`dmt_Project.getCurrentProjectInfo()`、`dmt_Schematic.getAllSchematicsInfo()` |
| 通用 | 打开文档/保存/等待 | `dmt_EditorControl.openDocument(uuid)`、`waitForDocumentReady(tabId)`、`dmt_Project.waitForReady(uuid)`、`sch_Document.save()`、`pcb_Document.save()` |
| 通用 | 版本/路径 | `sys_Environment.getEditorCurrentVersion(onlySemantic)`、`sys_FileSystem.getProjectsPaths()`（仅半/全离线可用，在线须 `try/catch`，见 SC-14） |
| S2（首选 Source） | 原理图源数据读写 | `sch_SourcePrimitiveComponent.(add\|remove\|get\|addNetFlag)`（跨封装替换因 BBox 差 >5% 会 `REPLACE_REJECTED`，走 `remove+add` 后用画布 `modify(newId,{uniqueId:oldUid})` 还原 UID 保 PCB 映射，见 SC-09/SC-22）、`sch_SourcePrimitiveWire.(add\|remove)`、`sch_SourcePrimitiveAttribute.(addNetLabel\|updateNetLabel\|removeNetLabel)`、`sch_SourcePin.(getGeometry\|setNoConnect)`（`getGeometry` 传 `primitiveId`；空脚打 NC 必须用 `setNoConnect`，见 SC-22/SC-23） |
| S2/S3（整包离线审计） | 多页原理图一次拉取 | `sys_FileManager.getSchematicFile()`（先显式切至目标主原理图页并核验 `docInfo` 防多板串板，一次导出全页 `.epru` + `DEVICE` 源码离线查悬空标识与核算 BOM，比逐页切签快 10× 且避 `getProjectFile()` 超 8MB 限制，见 SC-21） |
| S2（Barrier） | Source 写入等待栅栏 | `sch_SourceDocument.waitForPersistReady({projectId})`、`sch_Document.waitForAllDocsConsistent({timeoutMs})` |
| S2（画布回退） | 放置器件 / 连线 / 引脚 / BBox | `sch_PrimitiveComponent.create(...)`、`createNetFlag(type, net, x, y, rot)`（地符号 `type` 须传 `'Ground'` 勿传 `'GND'`，方向见 SC-08/SC-09）、`getAllPinsByPrimitiveId(id)`、`sch_Primitive.getPrimitivesBBox([id])`、`sch_PrimitiveWire.create(line, net)`（仅主干传一次 `net`，已有 netflag 省略，见 SC-07）、`sch_Primitive*.getAll()` |
| S3 | 原理图原生 ERC 与网表 | `sch_Drc.check(false, false, true)`（必须三参返回详情列表；删建导线后须在独立 eval 或 `save()` 后复核，见 SC-07）、`sch_Netlist.getNetlist()`（用于核对 SCH↔PCB 网表同步，见 SC-06） |
| P1 | 读/写 PCB 规则 | `pcb_Drc.getAllRuleConfigurations(true)`、`getCurrentRuleConfiguration()`、`getCurrentRuleConfigurationName()`、`overwriteCurrentRuleConfiguration(cfg)`、`createNetClass(...)`、`createDifferentialPair(...)` |
| P2 | 原理图→PCB / 布局 | `pcb_Document.importChanges(undefined, true)`（强同步并刷新网表，见 SC-06）、`pcb_Primitive.getPrimitivesBBox([id])`、`autoLayout()`（先 `typeof`） |
| P2/P3 | PCB 图元与铺铜创建/重建 | `pcb_PrimitiveComponent / Line / Polyline / Via / Pad / Pour .getAll()、create、modify、delete`（删锁定线先 `modify(id, {primitiveLock:false})`；同网同层同宽共线 `create` 会自动合并，见 PC-05）；创建铺铜 `pcb_PrimitivePour.create(net, layer, complexPolygon, 'solid', false, name, priority, lineWidth, false)`（去孤岛后必跑 `drc_check.py` 防孤孔断网，见 PC-07）；重建铺铜用 **`pcb_PrimitivePour.rebuildAllCopperRegions()`** / `rebuildCopperRegionsByLayer(layer)`（勿直接 `return` 其返回值，含数十 KB 多边形，见 PC-04） |
| P2 | 板框/多边形 | `pcb_PrimitivePolyline.create(net, layer, polygon, lineWidth)`、`pcb_MathPolygon.createPolygon([...])` |
| P3 | 清线与手动布线 | `clearRouting(type)`（用前须 `pcb_routing_guard.py snapshot` 护孔；全流程仅手工调用 `pcb_PrimitiveVia.create` + `pcb_PrimitiveLine.create`，跨层须先孔后线见 PC-10；**永久禁 `autoRouting`/`startAutoRouting` 见 PC-09**） |
| P4/M1 | PCB 严格 DRC | `pcb_Drc.check(true, false, true)`（verbose=true 返回分类数组） |
| M1/M2 | 制造文件导出 | `pcb_ManufactureData.getGerberFile(...)`、`getBomFile('BOM','csv')`、`getPickAndPlaceFile('CPL','csv','mm')` |
| 通用 | 修改图元状态 | PCB 用 `prim.toAsync()` → `setState_*()` → `done()`；SCH 移动普通器件优先画布 **`sch_PrimitiveComponent.modify(id, {x, y})`**（完好保留封装/BOM，避开 Source `update` SC-01 坑）；旋转/移动电源/地 `netflag` 用 `prim.toAsync()` → `setState_Rotation()/setState_X()` → `done()` |

## 永久禁用与默认拦截（红线）

- **下单接口（永久拦截）**：`pcb_ManufactureData.placePcbOrder / placeSmtComponentsOrder / placeComponentsOrder`、`sch_ManufactureData.placeComponentsOrder / placeSmtComponentsOrder` —— `cli_client.py` 发送前硬拦截。
- **自动布线接口（PC-09 永久拦截）**：`pcb_Document.autoRouting`、`startAutoRouting` —— `cli_client.py` 发送前硬拦截，PCB 走线必须由工程师/Agent 按规则逐网规划并手动落线。
- **卡死导出接口（BR-06 默认拦截）**：`getPdfFile`、`getSvgFile`、`getPngFile`、`getDxfFile`、`getExportDocumentFile` —— 实测可致 EDA 失联；需离线可视化预览改用 `pcb_routing_guard.py snapshot-board` + `render-svg`。

---

## 高频写操作黄金 JS 范例（4.1.128 实测，顶层 `await` + `return`）

> 通过 `python $S/scripts/cli_client.py exec snippet.js` 执行；切勿外包无 `return` 的 IIFE。

### 1. 原理图：查询工程三元组 + 移动器件（避 SC-01）+ 分色虚线模块框 + 两阶段安全移线（避 SC-07/SC-09/SC-10）
```js
// 移动普通器件优先画布 modify（保留封装与 BOM，避开 Source update SC-01 坑）
await eda.sch_PrimitiveComponent.modify(primId, { x: 420, y: -180 });
// 放地符号传 'Ground'（勿传 'GND' 防挂起 SC-09）；已挂 netflag 的导线不传 net（避 SC-07）
await eda.sch_PrimitiveComponent.createNetFlag('Ground', 'GND', 420, -220, 0);
await eda.sch_PrimitiveWire.create([420, -180, 420, -220]);
// 画按电路类型分色的虚线模块框（lineType=1 DASHED, fillColor='none'）与框内左上双行标题
await eda.sch_PrimitiveRectangle.create(30, 790, 520, 290, 8, 0, '#C0392B', 'none', 2, 1, null, null);
await eda.sch_PrimitiveText.create(45, 768, '1. 电源输入防护与 5V DC-DC', 0, '#C0392B', null, 15, true, false, false, 1);
await eda.sch_PrimitiveText.create(45, 750, 'VIN 12V → 5V | SY8113CADC', 0, '#555555', null, 8, false, false, false, 1);
// 搬移已有导线必须用嵌套 4 元段数组 + toAsync 并同步移位导线 Name 标签（避 SC-10）
w.toAsync(); w.setState_Line([[100, 200, 180, 200]]); w.setState_Net('RS485TOUT'); await w.done();
nameAttr.toAsync(); nameAttr.setState_X(140); nameAttr.setState_Y(200); await nameAttr.done();
await eda.sch_Document.save();
return { ok: true };
// 注意：三参 ERC 须在独立下一次 exec 中运行，防同 eval 缓存假象（SC-07）：
// const erc = await eda.sch_Drc.check(false, false, true); return { count: (erc||[]).length, erc };
```

### 1a. 原理图 Source 建件与多分支单组布线（最快最稳，避 SC-03/SC-12/SC-13）
```js
const ctx = { projectId, schematicName, pageName };
// 1) 按立创 C 编号取精确 libraryUuid/name，走 Source add（勿将 getByLcscIds 对象直接喂画布 create）
const [dev] = await eda.lib_Device.getByLcscIds(['C391706']);
await eda.sch_SourcePrimitiveComponent.add({ ...ctx, libraryUuid: dev.libraryUuid, name: dev.name, designator: 'D1', x: 330, y: 860, rotation: 270 });
// 2) 同一 T 型节点的所有支路拼成嵌套 4 元段数组单次 add，确保网表合并与自动结圆点
const poly = pts => Array.from({ length: Math.floor((pts.length - 2) / 2) }, (_, i) => pts.slice(i * 2, i * 2 + 4));
await eda.sch_SourcePrimitiveWire.add({ ...ctx, line: [...poly([260, 910, 330, 910, 375, 910]), ...poly([330, 910, 330, 880])] });
await eda.sch_SourceDocument.waitForPersistReady({ projectId });
await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 30000 });
// 3) 跨封装 remove+add 后还原原 Unique ID 保 PCB 关联不断 + 批量给空引脚打 NC 标记（避 SC-22/SC-23）
// 须在目标页 openDocument + waitForAllDocsConsistent 后执行：
await eda.sch_PrimitiveComponent.modify(newPrimId, { uniqueId: oldUniqueId });
const pins = (await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(compId)) || [];
for (const p of pins) {
  if (ncPinNums.has(String(p.getState_PinNumber ? p.getState_PinNumber() : p.pinNumber))) {
    await eda.sch_SourcePin.setNoConnect({ ...ctx, primitiveId: compId, pinId: p.getState_PrimitiveId(), noConnect: true });
  }
}
return { ok: true };
```

### 1b. 原理图：统一 0° 标识朝向、隐藏冗余属性与标准化接口引脚定义块
```js
// 1) 移动并统一元器件标识/网络标签为 0° 水平正向（alignMode=1 左对齐，避开本体/导线遮挡）
const attr = await eda.sch_PrimitiveAttribute.get(attrId);
attr.toAsync(); attr.setState_X(nx); attr.setState_Y(ny); attr.setState_Rotation(0); await attr.done();
// 2) 隐藏易造成遮挡的冗余属性（如 Voltage Rated / 重复的 Manufacturer Part）
const noisy = await eda.sch_PrimitiveAttribute.get(noisyAttrId);
noisy.toAsync(); noisy.setState_ValueVisible(false); noisy.setState_KeyVisible(false); await noisy.done();
// 3) 在模块框内紧邻连接器下方绘制统一风格的标准化引脚定义块（alignMode=1 LEFT_TOP，行距 16-18）
await eda.sch_PrimitiveText.create(905, 338, 'H3 外部总线接口 (HC-1.25-4A)', 0, '#117864', null, 10, true, false, false, 1);
await eda.sch_PrimitiveText.create(905, 318, '1: GND        2: 485A', 0, '#2C3E50', null, 9, false, false, false, 1);
await eda.sch_PrimitiveText.create(905, 300, '3: 485B       4: VIN (12V输入)', 0, '#2C3E50', null, 9, false, false, false, 1);
await eda.sch_Document.save();
return { ok: true };
```

### 2. PCB：读取器件焊盘精确坐标（先看焊盘再画线）
```js
const pads = (await eda.pcb_PrimitivePad.getAll()) || [];
const out = pads.slice(0, 200).map(p => ({
  id: p.getState_PrimitiveId ? p.getState_PrimitiveId() : p.primitiveId,
  net: p.getState_Net ? p.getState_Net() : p.net,
  layer: p.getState_Layer ? p.getState_Layer() : p.layer,
  x: p.getState_X ? p.getState_X() : p.x,
  y: p.getState_Y ? p.getState_Y() : p.y,
}));
return { padCount: pads.length, sample: out };
// 整板建议直接运行：python $S/scripts/pcb_routing_guard.py snapshot-board --out board.json
// 离线七维一键守卫：python $S/scripts/pcb_routing_guard.py audit-all --input board.json --baseline mech.json
```

### 3. PCB：按 `hw_calc.py route-path` 顶点批量画 45° 走线 / 解锁删线 / 安全重建铺铜
```js
// 1) 解锁再删锁定铜线（PC-05）
await eda.pcb_PrimitiveLine.modify(oldLineId, { primitiveLock: false });
await eda.pcb_PrimitiveLine.delete(oldLineId);
// 2) 跨层走线须严格“先孔后线”（PC-10）：先 create Via，再以过孔中心为端点画 Top/Bottom 铜线（单批 <=15 段，BR-03）
const segsMil = [[100, 100, 120, 100], [120, 100, 140, 120], [140, 120, 140, 200]];
for (const [x1, y1, x2, y2] of segsMil) {
  await eda.pcb_PrimitiveLine.create('3V3', 1, x1, y1, x2, y2, 12); // width=12mil
}
// 3) 全部定稿后再重建铺铜，严禁直接 return 137KB 原始多边形数组（PC-04）
const rebuilt = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
await eda.pcb_Document.save();
return { ok: true, rebuiltCount: Array.isArray(rebuilt) ? rebuilt.length : 1 };
```

### 3b. PCB：统一 `0°` 丝印位号与对齐标注连接器引脚功能
```js
// 1) 统一元器件位号为 0° 水平正向、≥6mil 线宽、避开焊盘与本体遮挡（alignMode=3 LEFT_BOTTOM）
await eda.pcb_PrimitiveAttribute.modify(attrId, {
  x: nx, y: ny, rotation: 0, fontSize: 36, lineWidth: 6, alignMode: 3
});
// 2) 在顶层丝印 (Layer=3) 逐针对齐或成块添加连接器引脚功能标注（alignMode: 3=左下, 8=右中）
await eda.pcb_PrimitiveString.create(3, 1985, -516.7, 'VIN',  'default', 34, 6, 8, 0, false, 0, false, false);
await eda.pcb_PrimitiveString.create(3, 1985, -565.9, '485B', 'default', 34, 6, 8, 0, false, 0, false, false);
await eda.pcb_PrimitiveString.create(3, 1985, -615.2, '485A', 'default', 34, 6, 8, 0, false, 0, false, false);
await eda.pcb_PrimitiveString.create(3, 1985, -664.4, 'GND',  'default', 34, 6, 8, 0, false, 0, false, false);
await eda.pcb_Document.save();
const drc = await eda.pcb_Drc.check(true, false, true);
return { ok: true, drcCount: (drc || []).length };
```
