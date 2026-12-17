# 通用芯片特性审查法（10 维固有特性与品类陷阱）

本参考适用于 **S1 选型、S3 原理图评审（G1）、S4 入板锁定（G2）及替代料评估**，聚焦**具体一颗 IC 的芯片固有脾气、原厂手册隐藏约束与跨工艺/PCB 冲突**，与 `schematic-review.md`（系统级电路拓扑评审）互补。

## 目录

1. [通用芯片 10 维必查特性模型](#1-通用芯片-10-维必查特性模型)
2. [六大芯片品类高频隐性陷阱](#2-六大芯片品类高频隐性陷阱)
3. [结构化《芯片特性卡》沉淀与自动拦截](#3-结构化芯片特性卡沉淀与自动拦截)
4. [Pin-to-Pin 替代料强制比对项](#4-pin-to-pin-替代料强制比对项)

---

## 1. 通用芯片 10 维必查特性模型

拿到任何一颗陌生核心芯片（MCU、电源 IC、传感器、收发器、ADC、驱动器、射频模组）的**原厂对应版本 datasheet**，必须逐一核查以下 10 个维度；缺原厂手册或未查证项记为 `NEEDS_EVIDENCE`，绝不凭经验猜：

| 维 | 芯片固有特性 | 典型烧板/返工真坑 |
|---|---|---|
| **01** | **完整 MPN、封装后缀与 Errata** | 同系列不同后缀的引脚定义、工作电压、内建稳压/晶振、温度等级截然不同；只看主手册漏看官方 **Silicon Errata（芯片勘误表）** 已知硬件 Bug |
| **02** | **供电轨、上电时序与稳压电容 ESR** | 多电源轨（`VDDIO`/`VDDA`/`VCORE`）违反先后上电顺序致闩锁；老式 LDO（如 1117）遇超低 ESR MLCC 振荡；MCU `VCAP` 脚错容值导致内核起不来 |
| **03** | **引脚耐压、5V-Tolerant 与 ESD 钳位结构** | 非 5V-tolerant 引脚直连高压或已上电域连断电域，经内部上钳位 ESD 二极管倒灌超 $I_{inj(\max)}$ 烧脚或误顶起供电轨（必跑 `hw_calc.py esd-backfeed`） |
| **04** | **复位/上电默认态与 Strapping/地址锁存脚** | 上电瞬间引脚为高阻（Hi-Z）导致继电器/MOS/RS-485 `DE` 误触发占死总线；BOOT/Strapping 或 I2C 地址脚（`SA0`/`ADDR`）被外围上下拉误锁存进错误模式 |
| **05** | **关键外围硬约束与隐藏条件** | 晶振驱动电平与负载电容 $C_L$；开关电源最小导通时间/轻载跳频/自举电容；磁力计 Set/Reset 脉冲电容低阻零过孔闭环；USB PHY 内/外置 1.5kΩ 上拉 |
| **06** | **接口电气门限、总线地址与源阻抗** | 同总线多芯片 **I2C 7-bit 地址撞车**；总线电容过大拉垮上升沿；**SAR ADC 输入源阻抗超上限**导致静态测电压准、动态采样全飘 |
| **07** | **热阻、Exposed Pad 属性与峰值脉冲电流** | **大坑：底部散热焊盘（EPAD）并不全是 GND**——部分电源/运放/射频芯片 EPAD 为 `SW`/`VOUT`/`VIN` 或必须悬空，盲接地直接炸芯片；无线发射/Set-Reset/Flash 擦写的**瞬态峰值电流**远高于平均电流，按平均电流选 LDO/电容致掉电复位 |
| **08** | **物理场与制造/工艺敏感禁令** | 磁敏芯片**禁含镍 ENIG 沉金**（镍铁磁性致零偏与迟滞，选 HASL/OSP）且禁铁磁螺丝；气压/温湿度/MEMS 麦克风**禁超声波清洗、禁三防漆堵孔**；**WLCSP/裸片封装见强光漏电异常**；MEMS 远离热梯度与螺孔应力 |
| **09** | **封装引脚序、极性与钢网开窗** | 同封装名不同脚序（SOT-23-3 稳压器/MOS/三极管千变万化）；大面积底部 EPAD 须做分格钢网开窗（典型 50%–70%）防连锡与芯片浮起，热过孔考虑塞孔防锡流失 |
| **10** | **生命周期与 Pin-to-Pin 替代隐性差异** | NRND/EOL 停产风险；看似引脚兼容替代料的隐藏差异（反馈基准 `Vref` 0.6V vs 0.8V、`EN` 极性反转、最小稳定 ESR、软启动/限流点不同） |

---

## 2. 六大芯片品类高频隐性陷阱

- **MCU / SoC / FPGA**：查 Strapping/BOOT 上电采样电平、内置 PSRAM/Flash 占用的不可用 GPIO、模拟参考脚 `VREF+`/`VDDA` 独立滤波、调试口复用冲突、休眠唤醒脚漏电与官方 Errata。
- **电源 IC（LDO / Buck / Boost / PMIC）**：查 `Vref` 精确值、最大占空比/最小导通时间、输出电容 ESR 稳定区间、输入/输出电容直流偏压后有效容值、EPAD 电气网络、轻载 PFM 纹波对敏感模拟的影响、使能 `EN` 耐压与迟滞阈值。
- **通信收发器（RS-485 / CAN / USB / Eth）**：查共模耐压范围（RS-485 `-7V..+12V`）、默认失效保护（Fail-Safe）与单位负载（1/4 或 1/8 UL 决定最大节点数）、`DE/RE#` 复位态安全偏置、隔离芯片 CMTI 与副边供电电容、USB-C CC 独立 5.1kΩ。
- **精密模拟与 ADC / DAC / 运放**：查输入共模范围（是否 Rail-to-Rail）、输出摆幅、单位增益稳定与容性负载相补、SAR ADC 最大允许信号源阻抗与采样时间、基准源噪声与最低负载电容。
- **物理场传感器（磁力计 / IMU / 倾角 / 温湿度 / 气压 / 麦克风）**：查表面处理禁令（磁敏禁 ENIG）、双层无铜窗、紧固件材质、热源/应力隔离、开孔防堵（禁超声波清洗与三防漆）、I2C 地址引脚固定电平与上电校准时间。
- **射频模组与功率器件（Wi-Fi / BLE / LoRa / MOSFET / 驱动）**：查射频发射瞬态峰值电流（留足本地储能大电容）、天线净空区与 50Ω 馈线、MOSFET 驱动电压 $V_{GS}$ 是否完全进入低 $R_{DS(on)}$ 饱和区、半桥自举电容与死区。

---

## 3. 结构化《芯片特性卡》沉淀与自动拦截

快速评审可直接按第 1、2 节逐项口头核查；**正式量产板、含特殊工艺/敏感器件或多版复用项目**，建议基于 `assets/chip-card.template.json` 为核心 IC 建一份项目级 `chips.json`（每条必须填 `datasheet_rev` 与章节出处，严禁凭记忆编造），再用 `scripts/chip_guard.py` 做确定性硬检查：

```bash
# 1) 校验芯片卡溯源、EPAD 声明、与 process.json 工艺冲突（如磁敏禁 ENIG）、I2C 撞址及特殊工艺提醒
python $S/scripts/chip_guard.py check --chips chips.json --process process.json

# 2) 一键从芯片卡编译生成 placement-rules.json（直接喂给 pcb_routing_guard.py check-placement）
python $S/scripts/chip_guard.py export-placement --chips chips.json --out placement-rules.json
```

- **Fail-Closed 规则**：芯片声明 `has_epad: true` 但 `epad_net` 为空 → 报 `NEEDS_EVIDENCE`（拒绝默认当 GND）；芯片声明 `forbid_surface` 但 `process.json` 未声明 `surface` → 报 `NEEDS_EVIDENCE`；命中禁止表面处理或同总线 I2C 7-bit 地址冲突 → 直接 `BLOCK`（退出码 1）。

---

## 4. Pin-to-Pin 替代料强制比对项

换料（国产替代、缺货换料、BOM 归一）时，**严禁只看封装和引脚名相同就直接替换**，必须用 `chip_guard.py compare-sub` 对照原厂手册逐项比对：

```bash
python $S/scripts/chip_guard.py compare-sub --orig orig_chip.json --sub sub_chip.json
```

强制拦截以下隐性不兼容项：`package` 封装差异、`key_pins` 关键引脚序变化、`epad_net` 底部焊盘网络不同（替代料缺失或 `UNKNOWN` 报 `NEEDS_EVIDENCE`）、`temp_min_c`/`temp_max_c` 工作温度等级收窄（谨防商业级顶替工业级）、`en_polarity` 使能极性反转、`vref_v` 反馈基准不同（必须重算分压电阻）、`vin_max_v` 耐压缩水、`vin_min_v` 最低工作电压抬高、`continuous_current_a`/`peak_current_a` 载流能力缩水、`min_esr_ohm` 稳压稳定性要求变化、`fsw_khz` 开关频率偏差、`r_theta_ja_c_per_w` 热阻恶化、`iq_ua` 静态电流大增、`i2c.addr_7bit` 7 位总线地址变更、以及 `process_constraints` 新增表面处理禁令/特殊清洗防护要求或无铜禁布层（同时要求替代料具备原厂手册溯源，空输入拒绝假 PASS）。
