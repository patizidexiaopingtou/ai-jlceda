# S1 选型与库

范围到 Gerber：这里关心的是**器件电气与封装是否正确**，而不是下单成本。基础库/扩展库/换料费只在你另行做 SMT 下单时才有意义，仅作备注。

## 必做核对（G2 的依据）

1. **引脚数量与功能**：对照原厂 datasheet 逐脚核对符号。实测事故：系统库 Type-C 只有 8 脚、无 D+/D-（LB-02）。
2. **封装与实物**：封装名、焊盘尺寸、引脚 1 位置、极性。同封装不等于兼容替代料。
3. **关键值是否存在**：实测系统库搜不到 1.66kΩ，只能用 2kΩ 作安全替代并记录影响（该电阻决定充电芯片的充电电流）（LB-02）。
4. **阻容按型号搜**：系统库阻容按具体型号建（如 `0402WGF1002TCE`=10k 0402），没有通用 R/C；模糊搜索全是噪声（LB-01）。下表是实测可用的几个公开型号（均为立创基础库常见阻容，**仅作搜索关键字示例**，使用前请以你本机库实际搜索结果为准）：

| 值 | 封装 | 系统库型号 | 立创编号 |
|---|---|---|---|
| 10kΩ ±1% | 0402 | `0402WGF1002TCE` | C25744 |
| 4.7kΩ ±1% | 0402 | `0402WGF4701TCE` | C25900 |
| 100nF ±10% 50V | 0402 | `0402B104K500CT` | C152814 |
| 10uF ±10% 10V | 0805 | `0805B106K100NT` | C90544 |

5. **工艺可做性**：焊盘/孔径要符合所选工艺（如插件孔建议 ≥0.5mm、BGA 焊盘等，见 spec 库）。

> **本节引用的孔径/焊盘数值来自 `data/*.json`，人读表不得手改**；改动规范必须改数据文件后重跑 `scripts/spec_check.py --validate-data`。

## 相关 API

| 目的 | 接口 |
|---|---|
| 按关键字搜器件 | `eda.lib_Device.search(key, libraryUuid, classification, symbolType, itemsOfPage, page)` |
| 按立创编号取器件 | `eda.lib_Device.getByLcscIds(lcscIds, libraryUuid, allowMultiMatch)` |
| 系统库 UUID | `getAllLibrariesList()` **不含**系统库；系统库 UUID 用 `getSystemLibraryUuid()` 取得 |
| 放置原理图器件 | `eda.sch_PrimitiveComponent.create({libraryUuid, uuid}, x, y, subPartName, rotation, mirror, addIntoBom, addIntoPcb)`（x/y 单位 10mil） |

## 官方行为与 G2 强提醒

- **凡改值/换封装必重核 C 编号**：在 EDA 里修改“值”属性会清空或失配“供应商编号”（官方文档明文）；而 SMT 贴片若填了立创 C 编号会**以 C 编号为准**，改阻容值未同步更新 C 编号会直接贴错料。G2 入板锁定前必须逐颗复核。
- 网表属性含 `Supplier` / `Supplier Part`（C 编号）/ `Manufacturer(Part)` / `JLCPCB Part Class` / `Add into BOM` / `Convert to PCB`。
- `ELIB_DeviceJlcLibraryCategory` 只有 `STANDARD`（基础）与 `EXTEND`（扩展）两个成员。

## 已有工程 BOM 归一化（降 SKU / 降扩展库）推荐执行顺序

对已有量产板或成熟原理图做同参数合料（保留电气裕量前提下合并多品牌/低价/基础库料号）时，严格按三段隔离推进（详见 `SC-21/SC-22/PC-20`）：

1. **离线全量盘点与安全分组**：显式切至目标主原理图页后用 `sys_FileManager.getSchematicFile()` 一次性拉取全页 `.epru` 解析全板 BOM，按「**批次 1：0 改焊盘同封装合料**」与「**批次 2：跨封装合料**（0603↔0402、D5↔D6.3 等）」分组；每组核对耐压/功率/精度/介质/温漂/封装电流与极性（二极管 K/A、电解 +/- 逐脚复核）。
2. **三段独立同步 PCB 验收**：按 **0 改焊盘批次 → 用户器件标准化单项（先离线仿真防 2 层板定制 BGA 新增 NC 球撞死顶层走线）→ 跨封装批次** 顺序分步执行；每段在原理图走 `replace` 或 `remove(withWires:false)+add` + 画布 `modify(newId, { uniqueId: oldUid })` 还原 UID 保 PCB 映射不断，三参 ERC 0 悬空后再同步 PCB，段尾 `save()` + 严格 DRC 0 错误 + `snapshot-board` 留基线。
3. **跨封装局部让位与终审**：跨封装同步后仅微调确有冲突的目标器件位姿与局部走线，以 `board_old` vs `board_new` 验证所有非目标器件 0 移位，并重新导出原理图包核算最终 SKU 与扩展库减量。

## 仅在做 SMT 时才用（备注）

换料费（官方 member.jlc.com，2026-10-30）：经济型 基础库 0 元 / 扩展库 20 元·种；标准型 基础与扩展均 8 元·种。BOM 若填了嘉立创编号，**以编号为准**，错误编号比没有编号更危险。这些属于下单阶段，不在本 skill 流程内。
