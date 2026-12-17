#!/usr/bin/env python3
"""芯片特性卡确定性守卫（纯标准库，离线，零裸阈值）。

将核心 IC 的原厂手册特性沉淀为结构化 chips.json（模板见 assets/chip-card.template.json），
并与 process.json 工艺声明、同板多芯片总线及 P2 布局守卫打通闭环。

子命令：
  check            核验手册溯源、EPAD 电气属性、与 process.json 工艺冲突（如磁敏禁 ENIG）、
                   同总线 I2C 7-bit 撞址、峰值脉冲电流及特殊装配/清洗禁令
  compare-sub      Pin-to-Pin 替代料隐性差异拦截（封装/EPAD/EN极性/Vref/耐压/电流能力/ESR/I2C地址/工艺约束）
  export-placement 从芯片特性卡一键编译 placement-rules.json，直接喂给 pcb_routing_guard.py

退出码：0 声明范围内无阻断（允许 WARN）；1 检出硬违例（BLOCK）；2 缺依据/输入非法（NEEDS_EVIDENCE / BLOCKED）。
"""
import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULES_PATH = ROOT / "data" / "design-rules.json"


def load_chip_cfg():
    data = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    cfg = data.get("chip_guard")
    if not isinstance(cfg, dict) or "vref_tol_v" not in cfg or "peak_to_cont_warn_ratio" not in cfg:
        raise ValueError("data/design-rules.json 缺少 chip_guard 配置")
    return cfg


def _is_num(v):
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v)


def _norm_i2c_addr(raw):
    if isinstance(raw, bool):
        raise ValueError(f"非法 I2C 地址：{raw!r}")
    if isinstance(raw, int):
        val = raw
    elif isinstance(raw, str) and raw.strip():
        s = raw.strip()
        try:
            val = int(s, 16) if s.lower().startswith("0x") else int(s, 10)
        except ValueError as e:
            raise ValueError(f"无法解析 I2C 7-bit 地址：{raw!r}") from e
    else:
        raise ValueError(f"非法 I2C 地址：{raw!r}")
    if val < 0 or val > 127:
        raise ValueError(f"I2C 7-bit 地址超出 0x00–0x7F 范围：{raw!r}")
    return f"0x{val:02X}"


def _extract_chips(data):
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ValueError("chips 文件必须包含 schema_version=1")
    chips = data.get("chips")
    if not isinstance(chips, list) or not chips:
        raise ValueError("chips 必须为非空数组")
    return chips


def check_chips(chips_data, process_data=None, cfg=None):
    cfg = cfg or load_chip_cfg()
    peak_ratio = float(cfg["peak_to_cont_warn_ratio"])
    chips = _extract_chips(chips_data)

    issues = []
    advisories = []
    seen_refs = set()
    i2c_map = defaultdict(list)

    def add_issue(severity, code, refs, detail):
        issues.append({"severity": severity, "code": code, "refs": list(refs), "detail": detail})

    proc_surface = None
    has_process = process_data is not None
    if has_process:
        if not isinstance(process_data, dict):
            raise ValueError("process.json 必须为 JSON 对象")
        raw_surf = process_data.get("surface")
        if isinstance(raw_surf, str) and raw_surf.strip():
            proc_surface = raw_surf.strip().upper()

    for idx, ch in enumerate(chips):
        if not isinstance(ch, dict):
            raise ValueError(f"chips[{idx}] 不是对象")
        ref = str(ch.get("ref") or "").strip()
        mpn = str(ch.get("mpn") or "").strip()
        pkg = str(ch.get("package") or "").strip()
        if not ref or ref in seen_refs:
            raise ValueError(f"chips[{idx}] 位号 ref 缺失或重复：{ref!r}")
        if not mpn or not pkg:
            raise ValueError(f"{ref} 缺少必填完整型号 mpn 或封装 package")
        seen_refs.add(ref)

        # 1) 原厂手册溯源检查（不凭记忆编造）
        rev = str(ch.get("datasheet_rev") or "").strip()
        secs = ch.get("datasheet_sections")
        if not rev or not isinstance(secs, list) or not any(isinstance(s, str) and s.strip() for s in secs):
            add_issue(
                "NEEDS_EVIDENCE",
                "CHIP.PROVENANCE.MISSING",
                [ref],
                f"{ref} ({mpn}) 缺少原厂 datasheet 版本或章节出处，结论不得直接放行",
            )

        # 2) Exposed Pad 电气属性安全检查（绝不默认当 GND）
        epad = ch.get("epad")
        if not isinstance(epad, dict) or not isinstance(epad.get("has_epad"), bool):
            add_issue(
                "NEEDS_EVIDENCE",
                "CHIP.EPAD.UNDECLARED",
                [ref],
                f"{ref} ({mpn}) 未明确声明 epad.has_epad（true/false）",
            )
        elif epad["has_epad"]:
            enet = str(epad.get("epad_net") or "").strip()
            if not enet or enet.upper() == "UNKNOWN":
                add_issue(
                    "NEEDS_EVIDENCE",
                    "CHIP.EPAD.NET_UNKNOWN",
                    [ref],
                    f"{ref} ({mpn}) 含底部散热焊盘(EPAD)但未声明电气网络 epad_net，禁止默认接地",
                )
            elif enet.upper() not in ("GND", "AGND", "PGND", "DGND", "VSS"):
                add_issue(
                    "WARN",
                    "CHIP.EPAD.NON_GND",
                    [ref],
                    f"{ref} ({mpn}) 底部 EPAD 电气网络为 {enet}（非 GND），PCB 铺铜须防误连地平面",
                )

        # 3) 供电上下限与瞬态峰值电流校验
        pwr = ch.get("power") or {}
        if isinstance(pwr, dict):
            vmin, vmax = pwr.get("vin_min_v"), pwr.get("vin_max_v")
            if _is_num(vmax) and float(vmax) <= 0.0:
                raise ValueError(f"{ref} ({mpn}) 供电最大耐压 vin_max_v({vmax}) 必须为正数")
            if _is_num(vmin) and _is_num(vmax) and float(vmin) > float(vmax):
                raise ValueError(f"{ref} ({mpn}) 供电参数倒挂：vin_min_v({vmin}) > vin_max_v({vmax})")
            pk, cont = pwr.get("peak_current_a"), pwr.get("continuous_current_a")
            if (_is_num(pk) and float(pk) < 0.0) or (_is_num(cont) and float(cont) < 0.0):
                raise ValueError(f"{ref} ({mpn}) 电流参数不能为负：continuous={cont}, peak={pk}")
            if _is_num(pk) and _is_num(cont) and float(cont) > float(pk):
                raise ValueError(f"{ref} ({mpn}) 电流参数倒挂：continuous_current_a({cont}) > peak_current_a({pk})")
            if _is_num(pk) and _is_num(cont) and float(cont) > 0.0 and float(pk) >= float(cont) * peak_ratio:
                add_issue(
                    "WARN",
                    "CHIP.POWER.PEAK_TRANSIENT",
                    [ref],
                    f"{ref} ({mpn}) 瞬态峰值电流 {float(pk):.3f}A 远高于连续电流 {float(cont):.3f}A，须按峰值核算稳压器裕量与本地储能电容",
                )

        # 4) I2C 7-bit 地址收集
        i2c = ch.get("i2c")
        if i2c is not None:
            if not isinstance(i2c, dict) or not str(i2c.get("bus") or "").strip() or i2c.get("addr_7bit") is None:
                raise ValueError(f"{ref} 的 i2c 字段须包含 bus 与 addr_7bit")
            bus_raw = str(i2c["bus"]).strip()
            addr = _norm_i2c_addr(i2c["addr_7bit"])
            i2c_map[(bus_raw.upper(), addr)].append(f"{ref}({mpn})")

        # 5) 芯片工艺禁令 vs process.json 交叉校验
        pc = ch.get("process_constraints") or {}
        if isinstance(pc, dict):
            forbid = [str(s).strip().upper() for s in (pc.get("forbid_surface") or []) if str(s).strip()]
            if forbid:
                if not has_process or proc_surface is None:
                    add_issue(
                        "NEEDS_EVIDENCE",
                        "CHIP.PROC.SURFACE_UNKNOWN",
                        [ref],
                        f"{ref} ({mpn}) 禁止表面处理 {forbid}，但未提供/未声明 process.json 的 surface 字段",
                    )
                elif any(proc_surface == f or proc_surface.startswith(f + "_") for f in forbid):
                    add_issue(
                        "BLOCK",
                        "CHIP.PROC.SURFACE_FORBIDDEN",
                        [ref],
                        f"{ref} ({mpn}) 禁止表面处理 {forbid}，与当前工艺声明 surface={proc_surface} 直接冲突",
                    )
            for flag, msg in (
                ("no_ultrasonic_clean", "禁止超声波清洗（防损伤内部 MEMS/腔体）"),
                ("no_conformal_coat_aperture", "敏感开孔区禁止三防漆/助焊剂堵塞"),
                ("light_sensitive", "裸片/WLCSP 封装见强光易漏电异常，须遮光防护"),
                ("non_magnetic_fasteners", "周边结构件须采用非磁性紧固件（316 不锈钢/黄铜/尼龙）"),
            ):
                if pc.get(flag) is True:
                    advisories.append({"ref": ref, "mpn": mpn, "flag": flag, "note": msg})
            keep_layers = pc.get("copper_keepout_layers") or []
            if keep_layers:
                advisories.append({
                    "ref": ref, "mpn": mpn, "flag": "copper_keepout_layers",
                    "note": f"芯片下方须建立无铜禁布窗，涉及铜层：{keep_layers}",
                })

        # 6) 复位/Strapping 风险汇总
        for sp in (ch.get("strapping_or_hiz_pins") or []):
            if isinstance(sp, dict) and sp.get("pin"):
                advisories.append({
                    "ref": ref, "mpn": mpn, "flag": "strapping_or_hiz",
                    "note": f"引脚 {sp['pin']}：{sp.get('reset_risk') or '核对上电/复位默认电平'}",
                })

    # 7) 同总线 I2C 7-bit 撞址硬拦截
    for (bus, addr), members in sorted(i2c_map.items()):
        if len(members) > 1:
            add_issue(
                "BLOCK",
                "CHIP.I2C.ADDR_COLLISION",
                members,
                f"总线 {bus} 存在 I2C 7-bit 地址冲突 {addr}：{' 与 '.join(members)}",
            )

    counts = {k: sum(1 for x in issues if x["severity"] == k) for k in ("BLOCK", "NEEDS_EVIDENCE", "WARN")}
    overall = (
        "BLOCK" if counts["BLOCK"]
        else "NEEDS_EVIDENCE" if counts["NEEDS_EVIDENCE"]
        else "PASS_WITH_WARN" if counts["WARN"]
        else "PASS"
    )
    return {
        "overall": overall,
        "chip_count": len(chips),
        "counts": counts,
        "issues": issues,
        "advisories": advisories,
    }


def _unwrap_single_chip(data, ref=None):
    if not isinstance(data, dict):
        raise ValueError("芯片 JSON 必须为对象")
    if "chips" in data:
        chips = _extract_chips(data)
        if ref:
            matched = [c for c in chips if str(c.get("ref") or "").strip() == ref]
            if not matched:
                raise ValueError(f"未找到指定位号 {ref}")
            return matched[0]
        if len(chips) != 1:
            raise ValueError("chips 含多颗器件，请通过 --ref 指定待比对位号")
        return chips[0]
    return data


def compare_substitute(orig_chip, sub_chip, cfg=None):
    """拦截 Pin-to-Pin 替代料的 10 类隐性电气/封装/工艺不兼容项；缺失关键字段时 Fail-Closed 报 NEEDS_EVIDENCE。"""
    cfg = cfg or load_chip_cfg()
    vref_tol = float(cfg["vref_tol_v"])
    diffs = []
    missing = []

    def bad(code, detail):
        diffs.append({"severity": "BLOCK", "code": code, "detail": detail})

    def need(field, detail):
        missing.append({"severity": "NEEDS_EVIDENCE", "code": "CHIP.SUB.FIELD_MISSING", "field": field, "detail": detail})

    # Fail-Closed：拒绝空对象/缺核心基线字段假 PASS，并核验替代料原厂手册溯源
    p_o, p_s = str(orig_chip.get("package") or "").strip(), str(sub_chip.get("package") or "").strip()
    if not p_o:
        need("orig.package", "原芯片缺少封装 package 字段，无法完成替代料比对")
    if not p_s:
        need("sub.package", f"替代料缺少封装 package 字段（原芯片为 {p_o or '未声明'}）")
    elif p_o and p_o.upper() != p_s.upper():
        bad("CHIP.SUB.PACKAGE_DIFF", f"封装不一致：{p_o} → {p_s}")

    sub_rev = str(sub_chip.get("datasheet_rev") or "").strip()
    sub_secs = sub_chip.get("datasheet_sections")
    if not sub_rev or not isinstance(sub_secs, list) or not [x for x in sub_secs if str(x).strip()]:
        need("sub.datasheet_provenance", "替代料缺少原厂 datasheet_rev 或 datasheet_sections 溯源（严禁凭记忆填参）")

    eo, es = orig_chip.get("epad") or {}, sub_chip.get("epad") or {}
    if not isinstance(eo.get("has_epad"), bool):
        need("orig.epad.has_epad", "原芯片未声明 epad.has_epad")
    if not isinstance(es.get("has_epad"), bool):
        need("sub.epad.has_epad", "替代料未声明 epad.has_epad")
    elif isinstance(eo.get("has_epad"), bool):
        if bool(eo.get("has_epad")) != bool(es.get("has_epad")):
            bad("CHIP.SUB.EPAD_DIFF", f"EPAD 属性不一致：{eo} → {es}")
        elif bool(es.get("has_epad")):
            enet_s = str(es.get("epad_net") or "").strip()
            enet_o = str(eo.get("epad_net") or "").strip()
            if not enet_s or enet_s.upper() == "UNKNOWN":
                need("epad.epad_net", "替代料声明含 EPAD 但缺少有效 epad_net（禁止默认当 GND）")
            elif not enet_o or enet_o.upper() == "UNKNOWN":
                need("orig.epad.epad_net", "原芯片含 EPAD 但缺少有效 epad_net")
            elif enet_o.upper() != enet_s.upper():
                bad("CHIP.SUB.EPAD_DIFF", f"EPAD 属性不一致：{eo} → {es}")

    po, ps = orig_chip.get("power"), sub_chip.get("power")
    if not isinstance(po, dict) or not po:
        need("orig.power", "原芯片缺少 power 电气参数段")
        po = {}
    if not isinstance(ps, dict) or not ps:
        need("sub.power", "替代料缺少 power 电气参数段")
        ps = {}
    if po.get("en_polarity"):
        if not ps.get("en_polarity"):
            need("power.en_polarity", f"替代料缺少 power.en_polarity（原芯片为 {po['en_polarity']}）")
        elif str(po["en_polarity"]).strip().lower() != str(ps["en_polarity"]).strip().lower():
            bad("CHIP.SUB.EN_POLARITY_DIFF", f"EN 使能极性反转：{po['en_polarity']} → {ps['en_polarity']}")
    if _is_num(po.get("vref_v")):
        if not _is_num(ps.get("vref_v")):
            need("power.vref_v", f"替代料缺少反馈基准 power.vref_v（原芯片为 {po['vref_v']}V）")
        elif abs(float(po["vref_v"]) - float(ps["vref_v"])) > vref_tol:
            bad("CHIP.SUB.VREF_DIFF", f"反馈基准 Vref 变化：{po['vref_v']}V → {ps['vref_v']}V，必须重算分压电阻")
    if _is_num(po.get("vin_max_v")):
        if not _is_num(ps.get("vin_max_v")):
            need("power.vin_max_v", f"替代料缺少最大耐压 power.vin_max_v（原芯片为 {po['vin_max_v']}V）")
        elif float(ps["vin_max_v"]) < float(po["vin_max_v"]):
            bad("CHIP.SUB.VIN_MAX_LOWER", f"最大输入耐压缩水：{po['vin_max_v']}V → {ps['vin_max_v']}V")
    if _is_num(po.get("vin_min_v")):
        if not _is_num(ps.get("vin_min_v")):
            need("power.vin_min_v", f"替代料缺少最低电压 power.vin_min_v（原芯片为 {po['vin_min_v']}V）")
        elif float(ps["vin_min_v"]) > float(po["vin_min_v"]):
            bad("CHIP.SUB.VIN_MIN_HIGHER", f"最低工作电压抬高：{po['vin_min_v']}V → {ps['vin_min_v']}V")
    if _is_num(po.get("continuous_current_a")):
        if not _is_num(ps.get("continuous_current_a")):
            need("power.continuous_current_a", f"替代料缺少持续载流 power.continuous_current_a（原芯片为 {po['continuous_current_a']}A）")
        elif float(ps["continuous_current_a"]) < float(po["continuous_current_a"]):
            bad("CHIP.SUB.CONT_CURRENT_LOWER", f"持续输出/载流能力缩水：{po['continuous_current_a']}A → {ps['continuous_current_a']}A")
    if _is_num(po.get("peak_current_a")):
        if not _is_num(ps.get("peak_current_a")):
            need("power.peak_current_a", f"替代料缺少峰值电流 power.peak_current_a（原芯片为 {po['peak_current_a']}A）")
        elif float(ps["peak_current_a"]) < float(po["peak_current_a"]):
            bad("CHIP.SUB.PEAK_CURRENT_LOWER", f"瞬态峰值电流能力缩水：{po['peak_current_a']}A → {ps['peak_current_a']}A")
    if _is_num(po.get("min_esr_ohm")):
        if not _is_num(ps.get("min_esr_ohm")):
            need("power.min_esr_ohm", f"替代料缺少最小稳定 ESR power.min_esr_ohm（原芯片为 {po['min_esr_ohm']}Ω）")
        elif float(ps["min_esr_ohm"]) > float(po["min_esr_ohm"]):
            bad("CHIP.SUB.ESR_STRICTER", f"输出电容最小 ESR 要求变严：{po['min_esr_ohm']}Ω → {ps['min_esr_ohm']}Ω（纯 MLCC 有振荡风险）")

    # 扩展电气/热/温度等级/引脚映射隐性差异拦截（仅当原芯片声明了对应字段时强制比对，向后兼容）
    fsw_tol = float(cfg.get("fsw_tol_ratio", 0.0))
    if _is_num(po.get("fsw_khz")):
        if not _is_num(ps.get("fsw_khz")):
            need("power.fsw_khz", f"替代料缺少开关频率 power.fsw_khz（原芯片为 {po['fsw_khz']}kHz）")
        elif float(po["fsw_khz"]) > 0.0 and abs(float(ps["fsw_khz"]) - float(po["fsw_khz"])) / float(po["fsw_khz"]) > fsw_tol:
            bad("CHIP.SUB.FSW_DIFF", f"开关频率变化超容差：{po['fsw_khz']}kHz → {ps['fsw_khz']}kHz（须重算电感与环路补偿）")
    rja_ratio = float(cfg.get("rja_increase_block_ratio", 1.0))
    if _is_num(po.get("r_theta_ja_c_per_w")):
        if not _is_num(ps.get("r_theta_ja_c_per_w")):
            need("power.r_theta_ja_c_per_w", f"替代料缺少热阻 power.r_theta_ja_c_per_w（原芯片为 {po['r_theta_ja_c_per_w']}°C/W）")
        elif float(ps["r_theta_ja_c_per_w"]) > float(po["r_theta_ja_c_per_w"]) * rja_ratio:
            bad("CHIP.SUB.THERMAL_WORSE", f"封装热阻显著恶化：{po['r_theta_ja_c_per_w']}°C/W → {ps['r_theta_ja_c_per_w']}°C/W（须重算结温）")
    iq_ratio = float(cfg.get("iq_increase_block_ratio", 1.0))
    if _is_num(po.get("iq_ua")):
        if not _is_num(ps.get("iq_ua")):
            need("power.iq_ua", f"替代料缺少静态电流 power.iq_ua（原芯片为 {po['iq_ua']}uA）")
        elif float(po["iq_ua"]) > 0.0 and float(ps["iq_ua"]) > float(po["iq_ua"]) * iq_ratio:
            bad("CHIP.SUB.IQ_HIGHER", f"静态电流大幅增大：{po['iq_ua']}uA → {ps['iq_ua']}uA（影响电池续航与待机功耗）")
    if _is_num(orig_chip.get("temp_min_c")):
        if not _is_num(sub_chip.get("temp_min_c")):
            need("temp_min_c", f"替代料缺少最低工作温度 temp_min_c（原芯片为 {orig_chip['temp_min_c']}°C）")
        elif float(sub_chip["temp_min_c"]) > float(orig_chip["temp_min_c"]):
            bad("CHIP.SUB.TEMP_RANGE_NARROWER", f"最低工作温度收窄：{orig_chip['temp_min_c']}°C → {sub_chip['temp_min_c']}°C（谨防商业级顶替工业级）")
    if _is_num(orig_chip.get("temp_max_c")):
        if not _is_num(sub_chip.get("temp_max_c")):
            need("temp_max_c", f"替代料缺少最高工作温度 temp_max_c（原芯片为 {orig_chip['temp_max_c']}°C）")
        elif float(sub_chip["temp_max_c"]) < float(orig_chip["temp_max_c"]):
            bad("CHIP.SUB.TEMP_RANGE_NARROWER", f"最高工作温度收窄：{orig_chip['temp_max_c']}°C → {sub_chip['temp_max_c']}°C（高温降额不足）")
    if isinstance(orig_chip.get("key_pins"), dict) and orig_chip["key_pins"]:
        skp = sub_chip.get("key_pins")
        if not isinstance(skp, dict) or not skp:
            need("key_pins", f"替代料缺少关键引脚序映射 key_pins（原芯片为 {orig_chip['key_pins']}）")
        else:
            for pname, pnum in orig_chip["key_pins"].items():
                if pname not in skp or str(skp[pname]).strip() == "":
                    need(f"key_pins.{pname}", f"替代料 key_pins 缺少引脚 {pname}（原芯片为 Pin {pnum}）")
                elif str(skp[pname]).strip().upper() != str(pnum).strip().upper():
                    bad("CHIP.SUB.PINOUT_DIFF", f"关键引脚 {pname} 脚序不兼容：Pin {pnum} → Pin {skp[pname]}（非 Pin-to-Pin 直接替代）")

    # I2C 7-bit 地址变更拦截（Pin-to-Pin 换料常见固件失联真坑）
    io_cfg, is_cfg = orig_chip.get("i2c"), sub_chip.get("i2c")
    if isinstance(io_cfg, dict) and io_cfg.get("addr_7bit") is not None:
        o_addr = _norm_i2c_addr(io_cfg["addr_7bit"])
        if not isinstance(is_cfg, dict) or is_cfg.get("addr_7bit") is None:
            need("i2c.addr_7bit", f"替代料缺少 i2c.addr_7bit（原芯片地址为 {o_addr}）")
        else:
            s_addr = _norm_i2c_addr(is_cfg["addr_7bit"])
            if s_addr != o_addr:
                bad("CHIP.SUB.I2C_ADDR_DIFF", f"I2C 7-bit 地址变更：{o_addr} → {s_addr}（固件驱动或总线地址将失效/冲突）")

    # 工艺/物理约束收紧拦截（新增禁表面处理、禁超声波清洗/三防漆、新增无铜禁布层）
    pco, pcs = orig_chip.get("process_constraints") or {}, sub_chip.get("process_constraints") or {}
    if isinstance(pco, dict) and isinstance(pcs, dict):
        o_forbid = {str(s).strip().upper() for s in (pco.get("forbid_surface") or []) if str(s).strip()}
        s_forbid = {str(s).strip().upper() for s in (pcs.get("forbid_surface") or []) if str(s).strip()}
        added_forbid = sorted(s_forbid - o_forbid)
        if added_forbid:
            bad("CHIP.SUB.SURFACE_FORBID_ADDED", f"替代料新增表面处理禁令 {added_forbid}，须重核 process.json")
        for flag, label in (
            ("no_ultrasonic_clean", "禁止超声波清洗"),
            ("no_conformal_coat_aperture", "敏感开孔禁止三防漆"),
            ("light_sensitive", "WLCSP/裸片见光敏感"),
            ("non_magnetic_fasteners", "要求非磁性紧固件"),
        ):
            if pcs.get(flag) is True and not (pco.get(flag) is True):
                bad("CHIP.SUB.PROCESS_STRICTER", f"替代料新增工艺/结构限制：{label}（{flag}）")
        o_keep = set(pco.get("copper_keepout_layers") or [])
        s_keep = set(pcs.get("copper_keepout_layers") or [])
        added_keep = sorted(s_keep - o_keep)
        if added_keep:
            bad("CHIP.SUB.KEEPOUT_ADDED", f"替代料新增芯片下方无铜禁布层 {added_keep}，须重核 PCB 铺铜/走线")

    overall = "BLOCK" if diffs else "NEEDS_EVIDENCE" if missing else "PASS"
    return {
        "overall": overall,
        "orig_mpn": orig_chip.get("mpn"),
        "sub_mpn": sub_chip.get("mpn"),
        "diff_count": len(diffs),
        "missing_count": len(missing),
        "diffs": diffs,
        "missing": missing,
    }


def export_placement_rules(chips_data, allow_empty=False):
    """从 chips.json 编译输出与 pcb_routing_guard.py check-placement 兼容的规则文件。"""
    chips = _extract_chips(chips_data)
    rules = []
    seen_ids = set()
    for ch in chips:
        ref = str(ch.get("ref") or "").strip()
        if not ref:
            raise ValueError("chip 缺少 ref")
        for idx, c in enumerate(ch.get("placement_constraints") or []):
            if not isinstance(c, dict):
                raise ValueError(f"{ref}.placement_constraints[{idx}] 不是对象")
            rtype = c.get("type")
            target = str(c.get("target_ref") or "").strip()
            if rtype not in ("near", "apart") or not target:
                raise ValueError(f"{ref} 布局约束必须含 type=near|apart 与 target_ref")
            if target == ref:
                raise ValueError(f"{ref} 布局约束 target_ref 不能指向自身 ({ref})")
            rid = str(c.get("id") or f"{ref}_{rtype.upper()}_{target}")
            if rid in seen_ids:
                raise ValueError(f"布局约束规则 ID 重复：{rid}")
            seen_ids.add(rid)
            item = {
                "id": rid,
                "type": rtype,
                "ref_a": ref,
                "ref_b": target,
                "reason": str(c.get("reason") or ""),
            }
            if rtype == "near":
                if not _is_num(c.get("max_mm")) or float(c["max_mm"]) <= 0.0:
                    raise ValueError(f"{item['id']} 缺少正数 max_mm")
                item["max_mm"] = float(c["max_mm"])
            else:
                if not _is_num(c.get("min_mm")) or float(c["min_mm"]) <= 0.0:
                    raise ValueError(f"{item['id']} 缺少正数 min_mm")
                item["min_mm"] = float(c["min_mm"])
            rules.append(item)
    if not rules and not allow_empty:
        raise ValueError("chips.json 中未声明任何 placement_constraints，无法生成 placement-rules.json（若确无距离约束可传 --allow-empty）")
    return {"schema_version": 1, "rules": rules}


def _write_json(path_str, payload, overwrite=False):
    p = Path(path_str)
    if p.exists() and not overwrite:
        raise ValueError(f"输出文件已存在，拒绝覆盖：{p}（如需覆盖请显式传 --overwrite）")
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="芯片特性卡确定性守卫（溯源/EPAD/工艺冲突/I2C撞址/替代料/布局导出）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ck = sub.add_parser("check", help="核验芯片特性卡及与 process.json 的跨阶段冲突")
    ck.add_argument("--chips", required=True, help="项目芯片特性卡 JSON")
    ck.add_argument("--process", help="工艺声明 process.json（用于校验表面处理等工艺禁令冲突）")
    ck.add_argument("--json-out", help="完整核验报告输出路径")
    ck.add_argument("--overwrite", action="store_true")

    cs = sub.add_parser("compare-sub", help="Pin-to-Pin 替代料隐性差异比对")
    cs.add_argument("--orig", required=True, help="原芯片特性 JSON")
    cs.add_argument("--sub", required=True, help="替代芯片特性 JSON")
    cs.add_argument("--ref", help="当文件含多颗芯片时指定位号")
    cs.add_argument("--json-out", help="比对报告输出路径")
    cs.add_argument("--overwrite", action="store_true")

    ep = sub.add_parser("export-placement", help="从芯片特性卡编译 placement-rules.json")
    ep.add_argument("--chips", required=True, help="项目芯片特性卡 JSON")
    ep.add_argument("--out", required=True, help="输出 placement-rules.json（默认拒绝覆盖）")
    ep.add_argument("--allow-empty", action="store_true", help="chips.json 无布局约束时允许输出空规则清单而不报错")
    ep.add_argument("--overwrite", action="store_true")

    a = ap.parse_args(argv)
    try:
        cfg = load_chip_cfg()
        if a.cmd == "check":
            chips_data = json.loads(Path(a.chips).read_text(encoding="utf-8"))
            proc_data = json.loads(Path(a.process).read_text(encoding="utf-8")) if a.process else None
            rep = check_chips(chips_data, proc_data, cfg)
            if a.json_out:
                _write_json(a.json_out, rep, overwrite=a.overwrite)
            print(f"{rep['overall']}  已核验 {rep['chip_count']} 颗核心芯片｜BLOCK={rep['counts']['BLOCK']} NEEDS_EVIDENCE={rep['counts']['NEEDS_EVIDENCE']} WARN={rep['counts']['WARN']}")
            for it in rep["issues"]:
                print(f"  - [{it['severity']}][{it['code']}] {it['detail']}")
            if rep["advisories"]:
                print(f"— 特殊工艺/引脚提醒（{len(rep['advisories'])} 条）：")
                for ad in rep["advisories"]:
                    print(f"  * {ad['ref']}({ad['mpn']}) [{ad['flag']}] {ad['note']}")
            return 1 if rep["overall"] == "BLOCK" else 2 if rep["overall"] == "NEEDS_EVIDENCE" else 0
        if a.cmd == "compare-sub":
            orig = _unwrap_single_chip(json.loads(Path(a.orig).read_text(encoding="utf-8")), a.ref)
            subc = _unwrap_single_chip(json.loads(Path(a.sub).read_text(encoding="utf-8")), a.ref)
            rep = compare_substitute(orig, subc, cfg)
            if a.json_out:
                _write_json(a.json_out, rep, overwrite=a.overwrite)
            if rep["overall"] == "PASS":
                print(f"PASS  替代料核心电气参数无已知阻断差异：{rep['orig_mpn']} → {rep['sub_mpn']}（仍须逐脚对照原厂手册）")
                return 0
            if rep["overall"] == "NEEDS_EVIDENCE":
                print(f"NEEDS_EVIDENCE  替代料缺少 {rep['missing_count']} 项关键参数，无法判定兼容：{rep['orig_mpn']} → {rep['sub_mpn']}")
                for m in rep["missing"]:
                    print(f"  - [{m['code']}] {m['detail']}")
                return 2
            print(f"BLOCK 替代料检出 {rep['diff_count']} 处不兼容差异：{rep['orig_mpn']} → {rep['sub_mpn']}")
            for d in rep["diffs"]:
                print(f"  - [{d['code']}] {d['detail']}")
            for m in rep["missing"]:
                print(f"  - [NEEDS_EVIDENCE][{m['code']}] {m['detail']}")
            return 1
        chips_data = json.loads(Path(a.chips).read_text(encoding="utf-8"))
        compiled = export_placement_rules(chips_data, allow_empty=a.allow_empty)
        _write_json(a.out, compiled, overwrite=a.overwrite)
        print(f"PASS  已从芯片特性卡编译 {len(compiled['rules'])} 条布局距离约束 → {a.out}")
        return 0
    except (ValueError, TypeError, KeyError, OSError, json.JSONDecodeError) as e:
        msg = str(e)
        print(msg if msg.startswith("BLOCKED:") else f"BLOCKED: {msg}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.exit(main())
