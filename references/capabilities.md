# 能力边界与诚实声明

本 skill 通用的是工程方法、确定性计算、自动化守卫与证据门禁；具体电路拓扑、器件选型、阻抗叠层与合规标准必须来自项目需求、原厂手册与实测。

| 能力域 | 实现方式 | 明确边界（绝不越界宣称） |
|---|---|---|
| **确定性硬件计算** | `hw_calc.py`（IPC-2221 线宽、LDO 结温、分压、Buck 电感/$I_{sat}$、RC、ESD 倒灌、TVS 钳位链、晶振 $C_L$、并联过孔，常量在 `data/hw-calc-constants.json`） | 属于标准工程公式估算，**不替代** 3D 电磁场/SI 阻抗求解器、热流场 CFD 仿真或实机温升/纹波测试 |
| **芯片特性与替代料守卫** | `chip-characteristics.md`（10 维芯片固有特性审查法）+ `chip_guard.py`（手册溯源、EPAD 非 GND 拦截、与 `process.json` 工艺冲突如磁敏禁 ENIG、I2C 7-bit 撞址、Pin-to-Pin 替代料比对与一键导出 `placement-rules.json`） | 不预打包侵权 datasheet 原文，也不凭记忆编造芯片参数；需基于原厂手册填写，不替代逐脚核对与官方 Errata 人工研读 |
| **工程读写（内置 CLI）** | 仅经 `cli_client.py` 调官方内置 CLI `invoke`（原理图优先 `SCH_Source*` + barrier，PCB 走画布 API，渐进查 `doc`，分批/save/回读） | 依赖客户端 ≥4.1.70 与用户会话（无网关/Bridge）；PCB Source 为 alpha 先 `typeof`；`getPdf/Svg/PngFile` 易卡死默认拦截；绝不关闭用户会话 |
| **原理图评审与美观守卫** | 五问工况 + 兄弟板基线 + 七大领域量化检查 + 零配置 `schematic_aesthetics_guard.py`（斜线/四线十字结/导线穿本体/电源地方向/压字）+ 三参 `sch_Drc.check` | 依赖网表/BOM 与原厂手册；缺手册或仅扫描 PDF 标待确认；ERC 与版面通过 ≠ 电路功能正确 |
| **选型与库** | 完整 MPN / 封装后缀 / 引脚逐一对照 datasheet | 不自动查 EOL/实时库存价格；**无法离线验证 C 编号与器件实物是否匹配** |
| **设计规则** | 加载嘉立创官方预设→建网络类/差分；`rules_check.py` 离线核对规则下限不低于工艺，并同步回读工程原生差分对、自定义网络类与爬电距离规则 | 检查的是**规则配置值**（DRC 的尺子），不是设计实际间距 |
| **布局与后布线审计** | `pcb_routing_guard.py`（机械孔白名单 `snapshot`/`verify-holes`、块级距离 `check-placement`、短线正交+45°短切角/零锐角/零直角 `check-routing`、QFN/DFN EPAD 拓扑识别与焊盘直出建议、电源最小线宽 `check-power-widths`）+ `pcb_teardrop.py` 安全圆弧焊盘泪滴 | 不替代原生 DRC、真实非矩形 3D 装配检查或全局自动布线求解；未实现的鼠线/可布线性评分一律记 `NOT_MEASURED` |
| **原生 DRC** | `drc_check.py`（strict + verbose，只读） | 范围受限于当前启用规则，须与 `rules_check.py` 配套使用 |
| **Gerber 独立复核** | `export_gerber.py` 导出；`gerber_guard.py` 离线反推板框、线宽、孔径/槽宽、阻焊桥、铜到板边、过孔外径/孔环/孔距、丝印到焊盘 | 阻焊桥与丝印为外接框近似；线距/焊盘距/丝印字高交给原生 DRC；不解析 IPC-D-356 反推网表 |
| **BOM / 坐标复核** | `export_bom_cpl.py` 导出规范化；`bom_cpl_guard.py` 格式与位号交叉校验 | 不判断贴片 0° 旋转/极性正误（需人工看 2D 预览），不联网核对 C 编号 |
| **门禁与本地封存** | `workflow.py`（dialogue 原话确认、按序、文件哈希绑定与自动撤销）+ `release.py`（当场重审+本地清单） | 用户确认 ≠ 电子签名或技术认证；仅本地封存 |
| **规范漂移监测（维护工具）** | `tools/spec_drift.py` 联网比对官方页数字（只报告不改库） | JS 渲染或 403 页报 `UNREADABLE/UNREACHABLE`，绝不当作“无漂移” |
| **Bring-Up / ECO 与高风险升级** | `bringup-and-eco.md` 提供冷态查短/限流上电/ECO 留痕规程与高风险强制人工签审矩阵 | 不操控物理仪器；高压市电、锂电 BMS、医疗/车规/特种设备与 RF/EMC 认证**必须人工专家复核与实测认证** |
| **永不做（红线）** | 下单、上传第三方、自动代填用户确认、擅自绕过工艺或安全边界 | 任何情况下禁止 |

## 统一退出码与放行口径

- **全脚本统一退出码**：`0` = 声明范围内无硬阻断（允许 WARN）；`1` = 检出硬违例/缺陷（BLOCK）；`2` = 缺工艺声明、缺证据、输入非法或 CLI 通道异常（BLOCKED / NEEDS_EVIDENCE）。
- 退出码 `0` **不代表电路正确，也不代表可直接量产**；本 skill 不替代实机测试、专业仿真与板厂人工工程审核。
