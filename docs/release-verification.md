# 公开版复核记录 / Public release verification

## 0.28 复验（2026-12-13，通用硬件全流程终版）

- 全仓 22/22 脚本（`scripts/` 18 个 + `tools/` 4 个）语法编译与 `--help` 全过
- `python3 -B tools/validate_skill.py .` → **38/38 PASS**（含 SKILL/CHANGELOG/README 三处版本一致与全部交接模板/常量表检查）
- `python3 -B tools/privacy_scan.py .` → **PASS (0 findings)**；`tools/make_fixtures.py --check` → **PASS**
- `python3 -B scripts/spec_check.py --validate-data` → **PASS (29+20 条规则，0 问题)**
- `python3 -B tests/run_tests.py` → **279/279 PASS**（含 `PG01–PG20`、`HC01–HC15`、`CG01–CG12`、`W29`）
- `python3 -B tests/test_geometry_audit.py` → **28/28 PASS**；`test_schematic_spec_check.py` → **53/53 PASS**（合计 **360 项自动测试全绿**）
- **EDA 4.1.128 真板只读实测（2026-12-13）**：`pcb_routing_guard.py` 在真实双层 PCB（`PCB6`）上实测通过——`snapshot`/`verify-holes` 精准冻结并核对 2 枚锁定 M3 机械孔，`LIVE_COMPONENTS_JS` 回读 40 个器件坐标，`LIVE_ROUTING_JS` 回读 278 条铜线线宽与带网过孔中心，`check-routing` 实测 `PASS（0 锐角、0 90° 直角）`。
- `tools/gen_flow_doc.py` 重新生成 `docs/workflow.html`，全量节点、门禁、26 条实测坑与 279 项测试数一致同步。

---

## 0.21 历史复验（2026-12-12）

日期：2026-12-12（**0.21** 复验）。范围：本 skill 当前**源文件与所附合成测试夹具**，不涵盖使用者后续创建的工程、私有环境和版本历史。本 skill 连 EDA 只走内置 CLI、不使用任何网关/Bridge；本次复验覆盖门禁撤销语义、封存加固、Gerber 层数核对、BOM/坐标规范化、CLI 通道与 DRC 取数失败处理。

## 隐私与供应链

- 本仓库没有 `.git` 历史随包，公开发布时务必**新建空仓库**，只上传脱敏目录，勿从未审查的私有仓库直接 push 全部历史。
- 移除了先前测试程序中拼接保存的个人/历史工程 ID；`tools/privacy_scan.py` 检查邮箱、用户绝对路径、RFC1918 内网地址、内部域名、常见 API token、SSH 私钥头、URL 内置密码和典型密钥赋值。
- 运行 `python tools/privacy_scan.py .` 检查本包；结果：0 个命中。**这不能从数学上保证不存在所有类型的敏感内容**，公开前仍需人工复核新增文件。
- 所有自带夹具由 `tools/make_fixtures.py` 生成，BOM/坐标与 Gerber 均为合成样例。真实 EDA 设计文件不分发。
- 本分支连 EDA 只走内置 CLI 的本地会话（无网络端口、无网关）；官方制造工艺 URL 是公开引用。
- 不包含真实 PCB 工程、BOM 采购账号、订单密钥、设备连接凭证或配置文件；`.gitignore` 拦截常见本地文件。GitHub Actions 在不同 Python 与系统上做静态和离线回归，但仓库发布前运行状态须以实际 CI 为准。

## 实测（2026-12-12，0.21 复验）

- `python tools/validate_skill.py .` → 32/32 PASS
- `python tools/make_fixtures.py --check` → PASS
- `python tools/privacy_scan.py .` → PASS (0 matches)
- `python -B tests/run_tests.py` → 231/231 PASS
- 内置 CLI 通道在 **EDA 4.1.128** 实测通过（health / exec / save 均 OK，`versionMatch:true`）
- `python -B tests/test_geometry_audit.py` → PASS（28 项）
- `python -B tests/test_schematic_spec_check.py` → PASS
- `python scripts/spec_check.py --validate-data` → PASS
- `tools/gen_flow_doc.py` 生成 `docs/workflow.html`，统计直接来自当次离线测试

## 0.21 复验范围

- **坏 zip 崩栈修复**：`bom_cpl_guard.board_from_gerber` 直接调用 `gerber_guard.read_package`，而 `BadZipFile` 既不是 `bom_cpl_guard.Unsupported` 也不是 `OSError`，会绕过 `main` 的 `except (Unsupported, OSError)` 抛 traceback。已在 `read_package` 把 `BadZipFile` 转成 `gerber_guard.Unsupported`，并在 `board_from_gerber` 把 `gg.Unsupported` 转译为本地 `Unsupported`。新增回归 K37（坏 Gerber zip 经 board_from_gerber → BLOCKED(2)、不 traceback）。
- **门禁与封存加固**：门禁以最近一条记录为准（通过后再记 2/3 即撤销）、`--bind` 只接受工程目录内相对路径、`workflow.json` 非法返回 BLOCKED 而非 traceback、`run` 不再改工作目录；封存拒绝重复指定文件与跨目录同名文件、复核报告脱敏、manifest 新增 `recheck`；`gerber_guard` 单层声明也要核对层数；`bom_cpl_guard` 规范化清洗与位号比较不区分大小写；`cli_client` 信封 `ok:true` 无 `value` 即阻断、多行 JSON 可解析、`discover()` 返回 health dict；`drc_check` 取数失败不得当作零错误。
- **写盘失败兜底**：`workflow.py confirm/init`、`drc_check --json-out`、`export_gerber`/`export_bom_cpl` 的产物写盘在磁盘满/权限/只读时转 `BLOCKED(2)` 而非 traceback；`release.py` 封存中途失败会 `rmtree` 清理半成品（新增回归 RL19）。
- **新增 Gerber 几何检查**：`gerber_guard` 从 Gerber 离线反推**阻焊桥**（焊盘开窗外接框近似、排除过孔开窗）、**铜到板边**（走线/焊盘边缘到板框线段几何距离）、**过孔外径/孔环/孔边距**（DRL 孔位匹配同心焊盘，板框校准尺度）、**插件孔焊环**（PTH−Via 分离，仅新版有 `*_Via.DRL`）。UNCOVERED 由 7 项降至 **3 项**。修正 `make_fixtures.py` 顶层焊盘越出板框的坐标 bug。新增回归 GG01–GG25、K35–K39、ES1–ES8、W27–W28。
- **版本口径**：本机 EDA 已升级到 **4.1.128**，内置 CLI 的 health/exec/save 在 4.1.126 与 4.1.128 均实测通过。
- **真实板端到端已验证（2026-12-11）**：在嘉立创EDA 4.1.128 的在线双层圆形板（23.5×23.4mm）上跑通 health → drc_check（0 错误）→ export_gerber（15 文件）→ gerber_guard（12 PASS / 2 WARN / 0 BLOCK）→ export_bom_cpl（BOM 23 / CPL 36）→ bom_cpl_guard（坐标极差 17.65×18.35 ≤ 板尺寸）。**过程中发现并修复圆弧被当直线（板尺寸错 3.5 倍）与圆开窗外接框误报（阻焊桥 0 vs 实际 0.15）两个缺陷**。
- **L2 假阴性验证（2026-12-11）**：在真实 Gerber 上离线篡改构造 6 类缺陷（孔环不足、板框内缩、缺层、板框断开、层数不符、坏 zip），全部正确报出；阻焊桥/丝印由合成回归 GG04/GG13 覆盖。过程中发现并修复 **`RoundRect`/`Rect` 宏未解析**（真实阻焊层 27/45 个开窗受影响，被当成 0 尺寸点）。
- **架构重构第 1 步（2026-12-11）**：抽出 `gerber_parse.py`（纯解析+几何，含调试 CLI），`gerber_guard.py` 753→385 行。
- **架构重构第 2 步（2026-12-11）**：`check_package` 277→28 行，拆为 `_Ctx` + 10 个检查函数；依赖顺序写入 docstring。
- **拆 `_audit`（2026-12-12）**：254 → 15 行编排 + `_Ctx` + 7 个检查函数；零行为改动（231/231、24 项 S 全过、单页/多页真实结果逐项一致）。
- **`--strict` 真板验证（2026-12-12）**：非 strict `exit 0`（声明范围无阻断）／strict **`exit 2`**（8 条 NEEDS_EVIDENCE → BLOCKED），两种语义符合设计。8 项中 5 项是明确不评估、3 项是**包内确实没有**（无 NPTH 文件、无槽、掩膜扩展需层配对）——提示已能区分「包里没有」与「工具算不出」。
- **补算插件孔间隙（2026-12-12）**：`min_th_hole_gap` 由 `coverage.none` 移入 `gerber`（与过孔同构的两两孔边距离），真实板得 0.65mm，`PCB.TH.HOLE_GAP` 待证据消失；`min_mask_expansion` 因需 GTL↔GTS 层间配对（配错层产出假数据）**明确不做**，reason 已改准。UNCOVERED 6→**5**。
- **原理图多页支持（2026-12-12）**：`--all-pages` 逐页 `openDocument` 采集、try/finally 切回原页；页列表取自工程 `schematic.page[]`。实测两页（P1 33 元件 + P2 7 元件）：**BLOCK 0、NEEDS_EVIDENCE 69、WARN 3**。**关键坑**：模块是页级的（`module.page_id`），跨页归属被判 `COMPONENT.OWNER ×40`——spec 草稿必须每页各出一个占位模块。
- **原理图通用性打磨（2026-12-12）**：coverage 改为七类全覆盖声明（查过且为零就 `count:0 + complete:true`，不写 false 含糊）；新增**模块标题反查**（spec 的 `modules[].title` 与图上同名文本匹配才认定，不猜）。真实页 NEEDS_EVIDENCE 57→**54**（覆盖 3 全消），再按 spec 声明标题后 MODULE.MISSING 49→**43**。
- **原理图采集深度（2026-12-12）**：查官方 API 后**推翻之前的错误结论**——引脚坐标与原生 NC 可从 `sch_PrimitiveComponent.getAllPinsByPrimitiveId()` 取得；ERC 分级须 `sch_Drc.check(false,false,true)` 才返回详情；`sch_PrimitiveWire.line` 是折线顶点序列（非单段）。据此实现 Stub 自动生成与网络归属，真实页 **BLOCK 2（误判）→ 0、NEEDS_EVIDENCE 300 → 57**。
- **原理图模块归属（2026-12-12）**：原理图无矩形模块框（rect 0 个）、spec 无 bbox 字段，故按**网络归属**推断导线模块：单模块 net 归属、跨模块与空 net 留空。真实页 MODULE.MISSING 72→49（剩 37 条空 net + 6 条跨页 + 6 标注，均为合理留空）。
- **原理图链路补全（2026-12-12）**：新增 `export_schematic_evidence.py`（内置 CLI 只读采集元件/BBox/引脚网络/导线/ERC）；在真实原理图（33 元件 / 108 引脚 / 66 导线）跑通「采集 → schematic_spec_check」，检查器正确识别 BLOCK 2（ERC 未通过）与 NEEDS_EVIDENCE（Stub/模块归属/目视记录）。**发现 `schematic_id` 为空、NC 缺布尔、ERC 计数不可得三个接口适配问题并修复**。
- **逐项验收（2026-12-11）**：14/14 脚本 `--help`、GB.* 13/13 测试覆盖（补 GG22 格式一致性、GG23 空板框）、BOM/CPL 21/21 覆盖（补 K38 位号重复、K39 mil 缺后缀）、8 个数据文件可加载且每条规则有来源、文档/软链/HTML 一致。
- **架构重构第 3 步之二（2026-12-11）**：aperture 解析改为表驱动（`SHAPE_PARSERS`），未识别宏记入 `unknown_shapes` 并报 `GB.APERTURE.UNKNOWN` WARN——把「静默 0 尺寸导致漏报」变成「明示结果可能不完整」。真实板全部识别（C/R/O/Rect/RoundRect 已覆盖）。
- **架构重构第 3 步之一（2026-12-11）**：规范库新增 `coverage` 段（15 gerber / 3 process / 6 none），`UNCOVERED` 改为数据生成；GG19 校验数据自洽、GG20 校验代码与数据一致。三步均**零行为改动**——真实板 11 项数值逐位一致、216 回归全过、全链路正常。
- **L3/L4/L5 验证（2026-12-11）**：门禁 init→确认→撤销→封存→拒绝覆盖→绑定失效全通过；异常输入（缺 process/layers、只读、越界 bind、未知任务、空文件）全部正确阻断；版本/软链/HTML/UNCOVERED 一致。过程中发现并修复 **占位符原话可绕过门禁**（`<用户原话>`/TODO/… 曾被当作真实确认）。
- **本次未做**：release 封存在线工程（在线工程无本地目录，需本地 .eprj3 工程）；`--strict` 严格模式未在真实板验证；L2 真阳性（丝印压焊盘/阻焊桥/焊环）待人工在 EDA 核对。

## 仍不能保证的部分

- **未在此次复核环境完成真实 EDA 端到端验证**（内置 CLI 通道 health/exec/save 已实测，但真实 DRC/Gerber 导出需在有 PCB 文档的会话里验证），无法声称已完成新用户机器上的真实一键绘图、原生 DRC 或真实导出端到端验证。
- 开发期曾在特定版本 EDA 的两层板上验证，不代表所有层数、版本或工厂工艺均支持。
- 每次制造前需核对最新官方规则，尤其多层、特殊工艺和国际站；任何零阻断结果都不等于生产批准。
- 内置 CLI 的 `invoke` 执行通道有较高权限，应只在受信任的本机 EDA 与受控脚本下使用；不要运行未经审查的远程 JS。
