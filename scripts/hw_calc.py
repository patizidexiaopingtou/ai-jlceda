#!/usr/bin/env python3
"""确定性通用硬件工程计算器（纯标准库，零裸阈值，常量来自 data/hw-calc-constants.json）。

用于消除大模型心算硬件公式时的算术误差，覆盖：
  trace-width   IPC-2221 载流线宽 + 选填线长直流电阻/压降(--round-trip 往返双程) + 实绘线宽校验
  fanout-gap    密脚扇出局部几何净距验算（平行 45° 转弯错位 bend / 交错过孔 via / 线穿孔间 lane）
  ldo-thermal   LDO/线性器件功耗（含 Iq）、压差校验、结温 Tj 与小板折减估算
  divider       电阻分压计算（正向求 Vout 或反向按 Vref/Vout 求上电阻）
  buck-inductor Buck 降压电感量、峰值/有效值电流、输入纹波电流、最小导通时间与防短路饱和 Isat
  boost-inductor Boost 升压电感量、输入平均/峰值/有效值电流、输出电容纹波、占空比与防饱和 Isat
  rc-filter     RC 低通截止频率 fc、时间常数 τ 与 10%-90% 上升时间
  i2c-pullup    I2C 总线上拉电阻上下限（Rp_min ~ Rp_max，UM10204，含外部已有上拉并联校核）
  esd-backfeed  跨电源域经输入 ESD 钳位二极管的倒灌电流与断电域顶起风险核算
  tvs-chain     TVS 钳位链不等式（Vin_max < Vrwm < Vbr < Vc_max < IC_abs_max）+ 温漂/裕量校验
  crystal-cl    晶振负载电容 CL 互算 + 可选起振负阻裕量(Gain Margin)验算
  via-current   大电流换层并联过孔数量估算（支持按实际钻径与孔壁镀铜厚度物理核算）
  bulk-cap      瞬态峰值脉冲电流下的本地储能电容压降核算（ΔV = I·Δt/C + I·ESR）
  clearance     IPC-2221B 中压/高压电气间隙查表与高风险安规升级提示
  mov-check     交流/直流压敏电阻(MOV)持续耐压与峰值击穿校核（含联锁短路旁路提醒）
  pptc-chain    PPTC 高温保持电流降额 + 串联防反接二极管耐流配合(IF > Itrip)校核

退出码：0 正常/PASS（允许 WARN）；1 工程约束违例（BLOCK）；2 输入非法或常量表缺失（BLOCKED）。
"""
import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONST_PATH = ROOT / "data" / "hw-calc-constants.json"


def load_const():
    return json.loads(CONST_PATH.read_text(encoding="utf-8"))


def _pos(val, name):
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val <= 0.0:
        raise ValueError(f"{name} 必须为正有限数")
    return float(val)


def _nonneg(val, name):
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val < 0.0:
        raise ValueError(f"{name} 必须为非负有限数")
    return float(val)


def calc_trace_width(
    current_a,
    temp_rise_c,
    copper_oz,
    layer="external",
    length_mm=None,
    max_drop_v=None,
    t_amb_c=None,
    round_trip=False,
    actual_width_mm=None,
    const=None,
):
    all_c = const or load_const()
    c = all_c["ipc2221"]
    cu = all_c["copper"]
    i_a = _pos(current_a, "current_a")
    dt = _pos(temp_rise_c, "temp_rise_c")
    oz = _pos(copper_oz, "copper_oz")
    if layer not in ("external", "internal"):
        raise ValueError("layer 必须为 external 或 internal")
    k = float(c["external_k"] if layer == "external" else c["internal_k"])
    b = float(c["b_exp"])
    cexp = float(c["c_exp"])
    area_mil2 = (i_a / (k * (dt ** b))) ** (1.0 / cexp)
    thickness_mil = oz * float(c["oz_to_mil"])
    width_mil = area_mil2 / thickness_mil
    width_mm = width_mil * float(c["mil_to_mm"])
    t_ref = float(cu["ref_temp_c"])
    if t_amb_c is not None and (isinstance(t_amb_c, bool) or not isinstance(t_amb_c, (int, float)) or not math.isfinite(t_amb_c)):
        raise ValueError("t_amb_c 必须为有限数")
    t_op = (t_ref if t_amb_c is None else float(t_amb_c)) + dt
    out = {
        "calc": "trace_width",
        "model": "IPC-2221",
        "status": "PASS",
        "inputs": {"current_a": i_a, "temp_rise_c": dt, "copper_oz": oz, "layer": layer},
        "area_mil2": round(area_mil2, 3),
        "width_mil": round(width_mil, 3),
        "width_mm": round(width_mm, 4),
        "t_op_c": round(t_op, 2),
        "model_note": "IPC-2221 为保守经验模型（未计邻近地平面散热与板厚）；精密大电流/内层热设计请结合 IPC-2152 与实测温升",
    }
    if t_amb_c is None:
        out["tamb_note"] = f"未指定 --tamb，按参考温度 {t_ref}°C 估算铜阻；高温工况(如 60-85°C)请显式传入 --tamb"
    if (max_drop_v is not None or round_trip) and length_mm is None:
        raise ValueError("指定 --max-drop-v 或 --round-trip 时必须同时提供 --length-mm")
    rec_w = width_mm
    if length_mm is not None:
        l_mm = _pos(length_mm, "length_mm")
        eff_l = l_mm * 2 if round_trip else l_mm
        if t_op <= float(cu["min_valid_temp_c"]):
            raise ValueError(f"工作温度 t_op={t_op}°C 低于有效物理下限 {cu['min_valid_temp_c']}°C")
        rho = float(cu["resistivity_ohm_mm_20c"]) * (1.0 + float(cu["temp_coeff_per_c"]) * (t_op - t_ref))
        if rho <= 0.0:
            raise ValueError(f"温度 {t_op}°C 下铜电阻率非线性失效")
        thick_mm = thickness_mil * float(c["mil_to_mm"])
        r_dc = rho * eff_l / (width_mm * thick_mm)
        v_drop = i_a * r_dc
        p_loss = i_a * v_drop
        out["inputs"]["length_mm"] = l_mm
        out["inputs"]["round_trip"] = bool(round_trip)
        out["effective_length_mm"] = round(eff_l, 3)
        out["rho_ohm_mm"] = round(rho, 8)
        out["dc_resistance_ohm"] = round(r_dc, 5)
        out["voltage_drop_v"] = round(v_drop, 5)
        out["power_loss_w"] = round(p_loss, 5)
        if max_drop_v is not None:
            v_lim = _pos(max_drop_v, "max_drop_v")
            w_drop_mm = rho * eff_l * i_a / (v_lim * thick_mm)
            rec_w = max(width_mm, w_drop_mm)
            v_drop_rec = i_a * (rho * eff_l / (rec_w * thick_mm))
            out["inputs"]["max_drop_v"] = v_lim
            out["width_for_ir_drop_mm"] = round(w_drop_mm, 4)
            out["recommended_width_mm"] = round(rec_w, 4)
            out["voltage_drop_at_recommended_v"] = round(v_drop_rec, 5)
            out["thermal_width_exceeds_drop_limit"] = bool(w_drop_mm > width_mm)
            out["limiting_factor"] = "ir_drop" if w_drop_mm > width_mm else "thermal"
    if actual_width_mm is not None:
        aw = _pos(actual_width_mm, "actual_width_mm")
        out["inputs"]["actual_width_mm"] = aw
        out["required_min_width_mm"] = round(rec_w, 4)
        if aw < rec_w:
            out["status"] = "BLOCK"
            out["violation"] = f"实绘线宽 {aw:.4f}mm 小于所需最小线宽 {rec_w:.4f}mm"
    return out


def calc_fanout_gap(kind, x_mm, y_mm, width_or_dia_mm, required_gap_mm):
    """密脚扇出局部几何净距验算（全部单位 mm）：bend / via / lane。"""
    if kind not in ("bend", "via", "lane"):
        raise ValueError("kind 必须为 bend / via / lane")
    for name, val in (("x_mm", x_mm), ("y_mm", y_mm)):
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
            raise ValueError(f"{name} 必须为有限数")
    x, y = float(x_mm), float(y_mm)
    w = _pos(width_or_dia_mm, "width_or_dia_mm")
    g = _pos(required_gap_mm, "required_gap_mm")
    if kind == "bend":
        if x <= 0.0:
            raise ValueError("bend 模式下 x_mm(平行中心距) 必须为正数")
        if y < -x:
            raise ValueError("bend 模式下 y_mm(外侧错位) 导致线序反转")
        center = (x + y) / math.sqrt(2)
        actual = min(x, center) - w
        min_req = None if (x - w < g - 1e-10) else max(0.0, math.sqrt(2) * (w + g) - x)
        target_label = "min_stagger_mm"
    elif kind == "via":
        actual = math.hypot(x, y) - w
        min_req = math.sqrt(max(0.0, (w + g) ** 2 - x ** 2))
        target_label = "min_dy_mm"
    else:
        if x < 0.0 or y <= 0.0:
            raise ValueError("lane 模式下 x_mm(中心距) 须非负且 y_mm(线宽) 须为正数")
        actual = x - (y + w) / 2
        min_req = (y + w) / 2 + g
        target_label = "min_center_dist_mm"
    ok = actual + 1e-10 >= g
    return {
        "calc": "fanout_gap",
        "kind": kind,
        "status": "PASS" if ok else "BLOCK",
        "inputs": {"x_mm": x, "y_mm": y, "width_or_dia_mm": w, "required_gap_mm": g},
        "actual_gap_mm": round(actual, 5),
        target_label: round(min_req, 5) if min_req is not None else None,
        "straight_too_close": (kind == "bend" and min_req is None),
    }


def calc_i2c_pullup(
    vdd_v,
    cb_pf,
    mode="fast",
    tr_ns=None,
    vol_v=None,
    iol_ma=None,
    existing_pullup_ohm=None,
    added_pullup_ohm=None,
    const=None,
):
    cfg = (const or load_const())["i2c"]
    vdd = _pos(vdd_v, "vdd_v")
    cb_f = _pos(cb_pf, "cb_pf") * 1e-12
    mode_tr = {
        "standard": float(cfg["standard_tr_ns"]),
        "fast": float(cfg["fast_tr_ns"]),
        "fast_plus": float(cfg["fast_plus_tr_ns"]),
    }
    mode_cb_max = {
        "standard": float(cfg["standard_cb_max_pf"]),
        "fast": float(cfg["fast_cb_max_pf"]),
        "fast_plus": float(cfg["fast_plus_cb_max_pf"]),
    }
    if tr_ns is not None:
        tr_val = _pos(tr_ns, "tr_ns")
        if mode not in mode_tr:
            raise ValueError("mode 必须为 standard / fast / fast_plus")
    elif mode in mode_tr:
        tr_val = mode_tr[mode]
    else:
        raise ValueError("mode 必须为 standard / fast / fast_plus")
    cb_max_pf = mode_cb_max[mode]
    is_low_vdd = vdd < float(cfg["low_vdd_threshold_v"])
    default_vol = vdd * float(cfg["low_vdd_vol_ratio"]) if is_low_vdd else float(cfg["default_vol_v"])
    vol = _nonneg(default_vol if vol_v is None else vol_v, "vol_v")
    if vdd <= vol:
        raise ValueError("vdd_v 必须大于 vol_v")
    if iol_ma is None:
        if is_low_vdd:
            # NXP UM10204 Table 10: 20mA Fast+ IOL 仅适用于 VDD > 2V；低压按 2mA 保守估算
            default_iol = float(cfg["low_vdd_iol_ma"])
        elif mode == "fast_plus":
            default_iol = float(cfg["fast_plus_iol_ma"])
        else:
            default_iol = float(cfg["default_iol_ma"])
    else:
        default_iol = iol_ma
    iol_a = _pos(default_iol, "iol_ma") / 1000
    rp_min = (vdd - vol) / iol_a
    rp_max = (tr_val * 1e-9) / (float(cfg["tr_factor"]) * cb_f)
    cb_ok = float(cb_pf) <= cb_max_pf
    feasible = (rp_min <= rp_max) and cb_ok
    violations = []
    if not cb_ok:
        violations.append(f"总线电容 Cb={cb_pf}pF 超过 NXP UM10204 {mode} 模式上限 {cb_max_pf}pF（须降电容或加 I2C 缓冲器）")
    if rp_min > rp_max:
        violations.append(f"无可行上拉区间：Rp_min({rp_min:.1f}Ω) > Rp_max({rp_max:.1f}Ω)")

    out = {
        "calc": "i2c_pullup",
        "model": "NXP-UM10204",
        "status": "PASS" if feasible else "BLOCK",
        "inputs": {"vdd_v": vdd, "cb_pf": cb_pf, "mode": mode, "tr_ns": tr_val, "vol_v": round(vol, 4), "iol_ma": round(iol_a * 1000, 3)},
        "rp_min_ohm": round(rp_min, 1),
        "rp_max_ohm": round(rp_max, 1),
        "cb_max_pf": cb_max_pf,
        "cb_within_spec": cb_ok,
        "feasible": feasible,
    }
    if existing_pullup_ohm is not None or added_pullup_ohm is not None:
        r_exist = _pos(existing_pullup_ohm, "existing_pullup_ohm") if existing_pullup_ohm is not None else None
        r_add = _pos(added_pullup_ohm, "added_pullup_ohm") if added_pullup_ohm is not None else None
        if r_exist is not None and r_add is not None:
            r_eq = (r_exist * r_add) / (r_exist + r_add)
        else:
            r_eq = r_exist if r_exist is not None else r_add
        out["inputs"]["existing_pullup_ohm"] = r_exist
        out["inputs"]["added_pullup_ohm"] = r_add
        out["effective_rp_ohm"] = round(r_eq, 1)
        if r_eq < rp_min:
            violations.append(f"并联等效上拉 {r_eq:.1f}Ω < Rp_min({rp_min:.1f}Ω)，灌电流超 IOL 致低电平 VOL 抬升")
        elif r_eq > rp_max:
            violations.append(f"并联等效上拉 {r_eq:.1f}Ω > Rp_max({rp_max:.1f}Ω)，上升沿超时")
    if violations:
        out["status"] = "BLOCK"
        out["feasible"] = False
        out["violation"] = "；".join(violations)
        out["violations"] = violations
    return out


def calc_ldo_thermal(
    vin_v,
    vout_v,
    i_load_a,
    r_theta_ja,
    t_amb_c,
    tj_max_c=None,
    v_dropout_v=None,
    i_q_ma=None,
    const=None,
):
    cfg = (const or load_const())["thermal"]
    vin = _pos(vin_v, "vin_v")
    vout = _nonneg(vout_v, "vout_v")
    if vin < vout:
        raise ValueError("vin_v 不能小于 vout_v")
    iload = _nonneg(i_load_a, "i_load_a")
    rja = _pos(r_theta_ja, "r_theta_ja")
    if isinstance(t_amb_c, bool) or not isinstance(t_amb_c, (int, float)) or not math.isfinite(t_amb_c):
        raise ValueError("t_amb_c 必须为有限数")
    tamb = float(t_amb_c)
    tj_max = _pos(cfg["default_tj_max_c"] if tj_max_c is None else tj_max_c, "tj_max_c")
    iq_a = (_nonneg(i_q_ma, "i_q_ma") / 1000) if i_q_ma is not None else 0.0
    pd_w = (vin - vout) * iload + vin * iq_a
    tj_c = tamb + pd_w * rja
    margin_c = tj_max - tj_c
    small_factor = float(cfg["small_board_rja_factor"])
    tj_small_c = tamb + pd_w * rja * small_factor

    violations = []
    warnings = []
    if v_dropout_v is not None:
        vdo = _nonneg(v_dropout_v, "v_dropout_v")
        if (vin - vout) < vdo:
            violations.append(f"输入输出压差 {vin - vout:.3f}V 小于最小压差 Vdropout={vdo:.3f}V，无法稳压")
    if tj_small_c > tj_max:
        warnings.append(
            f"紧凑双面板按 {small_factor}x RθJA 估算结温 Tj_small={tj_small_c:.1f}°C > Tj_max={tj_max:.1f}°C（须加大散热铜皮/热过孔或改用 Buck）"
        )

    if violations or margin_c < float(cfg["block_margin_c"]):
        status = "BLOCK"
    elif margin_c < float(cfg["warn_margin_c"]) or warnings:
        status = "WARN"
    else:
        status = "PASS"
    out = {
        "calc": "ldo_thermal",
        "status": status,
        "inputs": {
            "vin_v": vin, "vout_v": vout, "i_load_a": iload,
            "r_theta_ja_c_per_w": rja, "t_amb_c": tamb, "tj_max_c": tj_max,
        },
        "power_dissipation_w": round(pd_w, 4),
        "tj_c": round(tj_c, 2),
        "thermal_margin_c": round(margin_c, 2),
        "tj_small_board_est_c": round(tj_small_c, 2),
        "rja_note": f"原厂 RθJA 通常基于 JEDEC 2s2p 测试板；紧凑双面板实际热阻可达标称 {small_factor}x（估算结温 {tj_small_c:.1f}°C）",
    }
    if i_q_ma is not None:
        out["inputs"]["i_q_ma"] = round(iq_a * 1000, 4)
    if v_dropout_v is not None:
        out["inputs"]["v_dropout_v"] = float(v_dropout_v)
    if violations:
        out["violations"] = violations
    if warnings:
        out["warnings"] = warnings
    return out


def calc_divider(vin_v=None, r_top_ohm=None, r_bot_ohm=None, target_vout_v=None, vref_v=None):
    has_fwd = (vin_v is not None) or (r_top_ohm is not None)
    has_inv = (target_vout_v is not None) or (vref_v is not None)
    if has_fwd and has_inv:
        raise ValueError("正算(--vin/--r-top)与反算(--target-vout/--vref)参数互斥，不能混用")
    if has_inv:
        vout = _pos(target_vout_v, "target_vout_v")
        vref = _pos(vref_v, "vref_v")
        rbot = _pos(r_bot_ohm, "r_bot_ohm")
        if vout < vref:
            raise ValueError("target_vout_v 不能小于 vref_v")
        rtop = rbot * (vout / vref - 1.0)
        i_ma = (vout / (rtop + rbot)) * 1000
        return {
            "calc": "divider_solve_rtop",
            "status": "PASS",
            "inputs": {"target_vout_v": vout, "vref_v": vref, "r_bot_ohm": rbot},
            "r_top_ohm": round(rtop, 2),
            "divider_current_ma": round(i_ma, 4),
        }
    vin = _nonneg(vin_v, "vin_v")
    rtop = _nonneg(r_top_ohm, "r_top_ohm")
    rbot = _pos(r_bot_ohm, "r_bot_ohm")
    vout = vin * rbot / (rtop + rbot)
    i_ma = (vin / (rtop + rbot)) * 1000
    r_th = (rtop * rbot) / (rtop + rbot)
    return {
        "calc": "divider",
        "status": "PASS",
        "inputs": {"vin_v": vin, "r_top_ohm": rtop, "r_bot_ohm": rbot},
        "vout_v": round(vout, 5),
        "divider_current_ma": round(i_ma, 4),
        "thevenin_ohm": round(r_th, 2),
    }


def calc_buck_inductor(
    vin_max_v,
    vout_v,
    i_out_a,
    fsw_khz,
    ripple_ratio=None,
    i_lim_max_a=None,
    ton_min_ic_ns=None,
    const=None,
):
    cfg = (const or load_const())["buck"]
    vin = _pos(vin_max_v, "vin_max_v")
    vout = _pos(vout_v, "vout_v")
    if vin <= vout:
        raise ValueError("Buck 拓扑要求 vin_max_v > vout_v")
    iout = _pos(i_out_a, "i_out_a")
    fsw_hz = _pos(fsw_khz, "fsw_khz") * 1000
    rr = _pos(cfg["default_ripple_ratio"] if ripple_ratio is None else ripple_ratio, "ripple_ratio")
    if rr >= 2:
        raise ValueError("ripple_ratio >= 2 进入断续导通模式(DCM)，连续模式(CCM)电感公式不再适用")
    duty = vout / vin
    delta_i = iout * rr
    l_h = vout * (1.0 - duty) / (fsw_hz * delta_i)
    i_peak = iout + delta_i / 2
    i_rms = math.sqrt(iout * iout + (delta_i * delta_i) / 12)
    i_cin_rms = iout * math.sqrt(duty * (1.0 - duty))
    t_on_min_ns = (duty / fsw_hz) * 1_000_000_000
    i_sat_work = i_peak * float(cfg["isat_margin_factor"])
    i_sat_rec = i_sat_work

    violations = []
    out_inputs = {
        "vin_max_v": vin, "vout_v": vout, "i_out_a": iout,
        "fsw_khz": fsw_khz, "ripple_ratio": rr,
    }
    if i_lim_max_a is not None:
        ilim = _pos(i_lim_max_a, "i_lim_max_a")
        out_inputs["i_lim_max_a"] = ilim
        i_sat_rec = max(i_sat_work, ilim * float(cfg["ilim_sat_margin_factor"]))
        if ilim < i_peak:
            violations.append(
                f"芯片最大峰值限流点 ILIM={ilim:.3f}A < Buck 电感峰值电流 I_peak={i_peak:.3f}A，满载将触发逐周期限流/输出跌落"
            )
    if ton_min_ic_ns is not None:
        ton_ic = _pos(ton_min_ic_ns, "ton_min_ic_ns")
        out_inputs["ton_min_ic_ns"] = ton_ic
        if t_on_min_ns < ton_ic:
            violations.append(
                f"最高输入电压下最小导通时间 t_on_min={t_on_min_ns:.1f}ns < IC 规格 {ton_ic:.1f}ns，存在跳频/过压失控风险"
            )

    out = {
        "calc": "buck_inductor",
        "status": "BLOCK" if violations else "PASS",
        "inputs": out_inputs,
        "duty_cycle": round(duty, 4),
        "ripple_current_a": round(delta_i, 4),
        "inductance_uh": round(l_h * 1_000_000, 3),
        "i_peak_a": round(i_peak, 4),
        "i_rms_a": round(i_rms, 4),
        "i_cin_rms_a": round(i_cin_rms, 4),
        "t_on_min_ns": round(t_on_min_ns, 2),
        "recommended_isat_min_a": round(i_sat_rec, 4),
        "recommended_irms_min_a": round(i_rms, 4),
    }
    if i_lim_max_a is None:
        out["short_circuit_note"] = "未传入芯片峰值限流保护点 --ilim-max：量产选型须确保电感 Isat > IC 最大限流点 ILIM(max)，防输出短路瞬间饱和炸管"
    if violations:
        out["violations"] = violations
    return out


def calc_boost_inductor(
    vin_min_v,
    vout_v,
    i_out_a,
    fsw_khz,
    efficiency=None,
    ripple_ratio=None,
    i_lim_max_a=None,
    const=None,
):
    cfg = (const or load_const())["boost"]
    vin = _pos(vin_min_v, "vin_min_v")
    vout = _pos(vout_v, "vout_v")
    if vout <= vin:
        raise ValueError("Boost 拓扑要求 vout_v > vin_min_v")
    iout = _pos(i_out_a, "i_out_a")
    fsw_hz = _pos(fsw_khz, "fsw_khz") * 1000
    eta = _pos(cfg["default_efficiency"] if efficiency is None else efficiency, "efficiency")
    if eta > 1.0:
        raise ValueError("efficiency 必须 <= 1.0")
    rr = _pos(cfg["default_ripple_ratio"] if ripple_ratio is None else ripple_ratio, "ripple_ratio")
    if rr >= 2:
        raise ValueError("ripple_ratio >= 2 进入断续导通模式(DCM)，连续模式(CCM)电感公式不再适用")

    duty = 1.0 - (vin * eta) / vout
    if duty <= 0.0:
        raise ValueError("当前效率与压比下计算占空比 <= 0，请核对 vin_min_v / vout_v / efficiency")
    i_in_avg = (vout * iout) / (vin * eta)
    delta_i = i_in_avg * rr
    l_h = (vin * duty) / (fsw_hz * delta_i)
    i_peak = i_in_avg + delta_i / 2
    i_rms = math.sqrt(i_in_avg * i_in_avg + (delta_i * delta_i) / 12)
    i_cout_rms = iout * math.sqrt(duty / (1.0 - duty))
    i_sat_work = i_peak * float(cfg["isat_margin_factor"])
    i_sat_rec = i_sat_work

    violations = []
    warnings = []
    out_inputs = {
        "vin_min_v": vin, "vout_v": vout, "i_out_a": iout,
        "fsw_khz": fsw_khz, "efficiency": eta, "ripple_ratio": rr,
    }
    if duty > float(cfg["max_recommended_duty"]):
        warnings.append(
            f"最坏最低输入下占空比 D={duty:.3f} > {cfg['max_recommended_duty']}：右半平面零点(RHPZ)与导通损耗急剧恶化，建议提高输入电压或改选隔离/反激拓扑"
        )
    if i_lim_max_a is not None:
        ilim = _pos(i_lim_max_a, "i_lim_max_a")
        out_inputs["i_lim_max_a"] = ilim
        i_sat_rec = max(i_sat_work, ilim * float(cfg["ilim_sat_margin_factor"]))
        if ilim < i_peak:
            violations.append(
                f"芯片最大峰值限流点 ILIM={ilim:.3f}A < Buck 电感峰值电流 I_peak={i_peak:.3f}A，满载将触发逐周期限流/输出跌落"
            )
        if ilim < i_peak:
            violations.append(
                f"芯片最大峰值限流点 ILIM={ilim:.3f}A < 最坏电感峰值电流 I_peak={i_peak:.3f}A（最低输入下输入平均电流已达 {i_in_avg:.3f}A），将触发限流跌落"
            )

    status = "BLOCK" if violations else ("WARN" if warnings else "PASS")
    out = {
        "calc": "boost_inductor",
        "status": status,
        "inputs": out_inputs,
        "duty_cycle": round(duty, 4),
        "i_in_avg_a": round(i_in_avg, 4),
        "ripple_current_a": round(delta_i, 4),
        "inductance_uh": round(l_h * 1_000_000, 3),
        "i_peak_a": round(i_peak, 4),
        "i_rms_a": round(i_rms, 4),
        "i_cout_rms_a": round(i_cout_rms, 4),
        "recommended_isat_min_a": round(i_sat_rec, 4),
        "recommended_irms_min_a": round(i_rms, 4),
        "shutdown_pass_through_note": "异步 Boost 关断(EN=0)时输入仍经电感与整流二极管直通输出，须确认负载断电需求（必要时选 True Shutdown 芯片或外加隔离管）",
    }
    if i_lim_max_a is None:
        out["short_circuit_note"] = "未传入芯片峰值限流保护点 --ilim-max：量产选型须确保 ILIM > I_peak 且电感 Isat > ILIM(max)"
    if warnings:
        out["warnings"] = warnings
    if violations:
        out["violations"] = violations
    return out


def calc_rc_filter(r_ohm, c_nf, const=None):
    cfg = (const or load_const())["rc"]
    r = _pos(r_ohm, "r_ohm")
    c_f = _pos(c_nf, "c_nf") * 1e-9
    tau_s = r * c_f
    fc_hz = 1.0 / (2 * math.pi * tau_s)
    tr_s = tau_s * float(cfg["rise_time_10_90_factor"])
    return {
        "calc": "rc_filter",
        "status": "PASS",
        "inputs": {"r_ohm": r, "c_nf": c_nf},
        "fc_hz": round(fc_hz, 3),
        "tau_us": round(tau_s * 1_000_000, 4),
        "rise_time_10_90_us": round(tr_s * 1_000_000, 4),
    }


def calc_esd_backfeed(v_high_v, v_low_v, r_series_ohm, vf_v=None, limit_ma=None, vlow_load_ma=None, const=None):
    cfg = (const or load_const())["esd_backfeed"]
    vh = _nonneg(v_high_v, "v_high_v")
    vl = _nonneg(v_low_v, "v_low_v")
    r = _pos(r_series_ohm, "r_series_ohm")
    vf = _nonneg(cfg["default_vf_v"] if vf_v is None else vf_v, "vf_v")
    lim = _pos(cfg["default_limit_ma"] if limit_ma is None else limit_ma, "limit_ma")
    drop = vh - vl - vf
    inj_ma = (drop / r) * 1000 if drop > 0.0 else 0.0
    violations = []
    if inj_ma > lim:
        violations.append(f"ESD 二极管倒灌电流 {inj_ma:.4f}mA > 注入限值 {lim:.4f}mA")
    rail_lift_risk = False
    if vlow_load_ma is not None:
        vload = _nonneg(vlow_load_ma, "vlow_load_ma")
        if inj_ma > 0.0 and inj_ma >= vload:
            rail_lift_risk = True
            violations.append(
                f"倒灌电流 {inj_ma:.4f}mA ≥ 低压/断电域静态负载 {vload:.4f}mA，将顶起低电压电源轨导致复位异常/闩锁"
            )
    status = "BLOCK" if violations else "PASS"
    out = {
        "calc": "esd_backfeed",
        "status": status,
        "inputs": {
            "v_high_v": vh, "v_low_v": vl, "r_series_ohm": r,
            "vf_v": vf, "limit_ma": lim,
        },
        "injection_current_ma": round(inj_ma, 4),
        "within_limit": inj_ma <= lim,
        "rail_lift_risk": rail_lift_risk,
    }
    if vlow_load_ma is not None:
        out["inputs"]["vlow_load_ma"] = float(vlow_load_ma)
    elif vl == 0.0 and inj_ma > 0.0:
        out["rail_lift_note"] = "目标电源域处于断电态(v_low=0V)且存在倒灌电流：即使未超引脚损伤上限，仍须用 --vlow-load-ma 确认不会顶起电源轨导致 BOR 死锁"
    if violations:
        out["violations"] = violations
    return out


def calc_tvs_chain(vin_max_v, vrwm_v, vbr_min_v, vc_max_v, ic_abs_max_v, const=None):
    cfg = (const or load_const())["tvs"]
    vals = [
        ("vin_max_v", _pos(vin_max_v, "vin_max_v")),
        ("vrwm_v", _pos(vrwm_v, "vrwm_v")),
        ("vbr_min_v", _pos(vbr_min_v, "vbr_min_v")),
        ("vc_max_v", _pos(vc_max_v, "vc_max_v")),
        ("ic_abs_max_v", _pos(ic_abs_max_v, "ic_abs_max_v")),
    ]
    violations = []
    for (n1, v1), (n2, v2) in zip(vals, vals[1:]):
        if not (v1 < v2):
            violations.append(f"钳位链倒挂：{n1}({v1}V) 必须严格小于 {n2}({v2}V)")
    warnings = []
    vin_max, vrwm, vbr_min, vc_max, ic_abs = (v for _n, v in vals)
    vrwm_ratio = float(cfg["min_vrwm_margin_ratio"])
    vc_ratio = float(cfg["min_vc_margin_ratio"])
    cold_pct = float(cfg["cold_vbr_derating_pct"])
    vbr_cold_est = vbr_min * (1.0 - cold_pct / 100)
    if not violations:
        if vrwm < vin_max * vrwm_ratio:
            warnings.append(f"VRWM({vrwm}V) 距 Vin_max({vin_max}V) 裕量偏紧（建议 ≥{vrwm_ratio}×，防高温漏电流暴涨）")
        if ic_abs < vc_max * vc_ratio:
            warnings.append(f"IC_abs_max({ic_abs}V) 距 Vc_max({vc_max}V) 裕量偏紧（建议 ≥{vc_ratio}×，并核对 Vc 对应浪涌测试电流波形 8/20us vs 10/1000us）")
        if vbr_cold_est <= vin_max:
            warnings.append(f"低温 -40°C 下 Vbr 约负漂 {cold_pct}% 至 {vbr_cold_est:.2f}V ≤ Vin_max({vin_max}V)，低温工况存在误导通风险")
    status = "BLOCK" if violations else ("WARN" if warnings else "PASS")
    out = {
        "calc": "tvs_chain",
        "status": status,
        "inputs": dict(vals),
        "vbr_min_cold_est_v": round(vbr_cold_est, 3),
        "margins_v": {
            "vrwm_minus_vin_max": round(vrwm - vin_max, 3),
            "vbr_minus_vrwm": round(vbr_min - vrwm, 3),
            "ic_abs_minus_vc_max": round(ic_abs - vc_max, 3),
        },
        "violations": violations,
    }
    if warnings:
        out["warnings"] = warnings
    return out


def calc_crystal_cl(
    c1_pf=None,
    c2_pf=None,
    target_cl_pf=None,
    c_stray_pf=None,
    esr_ohm=None,
    freq_mhz=None,
    c0_pf=None,
    gm_ma_per_v=None,
    const=None,
):
    cfg = (const or load_const())["crystal"]
    cs = _nonneg(cfg["default_c_stray_pf"] if c_stray_pf is None else c_stray_pf, "c_stray_pf")
    has_fwd = (c1_pf is not None) or (c2_pf is not None)
    if has_fwd and target_cl_pf is not None:
        raise ValueError("正算(--c1-pf/--c2-pf)与反算(--target-cl-pf)参数互斥，不能混用")
    if target_cl_pf is not None:
        cl = _pos(target_cl_pf, "target_cl_pf")
        if cl <= cs:
            raise ValueError("target_cl_pf 必须大于 c_stray_pf")
        c_each = 2 * (cl - cs)
        out = {
            "calc": "crystal_solve_caps",
            "status": "PASS",
            "inputs": {"target_cl_pf": cl, "c_stray_pf": cs},
            "c1_c2_each_pf": round(c_each, 2),
        }
        cl_eff = cl
    else:
        c1 = _pos(c1_pf, "c1_pf")
        c2 = _pos(c2_pf, "c2_pf")
        cl_eff = (c1 * c2) / (c1 + c2) + cs
        out = {
            "calc": "crystal_cl",
            "status": "PASS",
            "inputs": {"c1_pf": c1, "c2_pf": c2, "c_stray_pf": cs},
            "effective_cl_pf": round(cl_eff, 3),
        }
    has_gm_params = any(x is not None for x in (esr_ohm, freq_mhz, c0_pf, gm_ma_per_v))
    if has_gm_params:
        if esr_ohm is None or freq_mhz is None or c0_pf is None:
            raise ValueError("校验起振裕量须同时提供 --esr-ohm、--freq-mhz 与 --c0-pf")
        esr = _pos(esr_ohm, "esr_ohm")
        f_hz = _pos(freq_mhz, "freq_mhz") * 1_000_000
        c0_f = _nonneg(c0_pf, "c0_pf") * 1e-12
        cl_f = cl_eff * 1e-12
        # gm_crit = 4 * ESR * (2*pi*f)^2 * (C0 + CL)^2 (单位 A/V，乘 1000 得 mA/V)
        gm_crit_ma_v = 4 * esr * ((2 * math.pi * f_hz) ** 2) * ((c0_f + cl_f) ** 2) * 1000
        out["inputs"].update({"esr_ohm": esr, "freq_mhz": float(freq_mhz), "c0_pf": float(c0_pf)})
        out["gm_crit_ma_per_v"] = round(gm_crit_ma_v, 4)
        min_gm_ratio = float(cfg["min_gain_margin"])
        if gm_ma_per_v is not None:
            gm_ic = _pos(gm_ma_per_v, "gm_ma_per_v")
            out["inputs"]["gm_ma_per_v"] = gm_ic
            margin = gm_ic / gm_crit_ma_v
            out["gain_margin"] = round(margin, 2)
            out["min_required_gain_margin"] = min_gm_ratio
            if margin < min_gm_ratio:
                out["status"] = "BLOCK"
                out["violation"] = f"晶振起振裕量 GM={margin:.2f} < 工程下限 {min_gm_ratio}（高低温下有停振风险，请降 ESR/降 CL 或换高跨导 MCU）"
    return out


def calc_via_current(
    current_a,
    current_per_via_a=None,
    drill_mm=None,
    plating_um=None,
    temp_rise_c=None,
    barrel_model="external",
    const=None,
):
    all_c = const or load_const()
    cfg = all_c["via"]
    ipc = all_c["ipc2221"]
    i_a = _pos(current_a, "current_a")
    sf = float(cfg["min_safety_factor"])
    if drill_mm is not None and current_per_via_a is not None:
        raise ValueError("--drill-mm 与 --per-via 互斥，请二选一")
    if barrel_model not in ("external", "internal"):
        raise ValueError("barrel_model 仅支持 external 或 internal")
    model = "fixed_per_via_estimate"
    extra = {}
    if drill_mm is not None:
        d_mm = _pos(drill_mm, "drill_mm")
        t_um = _pos(cfg["default_plating_um"] if plating_um is None else plating_um, "plating_um")
        dt = _pos(cfg["default_temp_rise_c"] if temp_rise_c is None else temp_rise_c, "temp_rise_c")
        k_val = float(ipc["external_k"] if barrel_model == "external" else ipc["internal_k"])
        area_mm2 = math.pi * d_mm * (t_um / 1000)
        area_mil2 = area_mm2 * float(ipc["mm2_to_mil2"] if "mm2_to_mil2" in ipc else cfg["mm2_to_mil2"])
        i_raw = k_val * (dt ** float(ipc["b_exp"])) * (area_mil2 ** float(ipc["c_exp"]))
        per_via = min(i_raw, float(cfg["max_via_current_cap_a"]))
        model = f"barrel_cross_section_ipc2221_{barrel_model}"
        extra = {
            "drill_mm": d_mm,
            "plating_um": t_um,
            "temp_rise_c": dt,
            "barrel_model": barrel_model,
            "k_factor": k_val,
            "barrel_area_mm2": round(area_mm2, 5),
            "estimated_current_per_via_a": round(per_via, 3),
            "model_note": (
                "默认 external_k 适用于两端连铜皮/平面散热良好的过孔；无大铜皮孤立孔或密排热耦合簇请加 --barrel-model internal 偏保守核算"
            ),
        }
    else:
        per_via = _pos(cfg["default_current_per_via_a"] if current_per_via_a is None else current_per_via_a, "current_per_via_a")
    min_vias = max(1, math.ceil((i_a * sf) / per_via))
    out = {
        "calc": "via_current",
        "model": model,
        "status": "PASS",
        "inputs": {"current_a": i_a, "current_per_via_a": round(per_via, 4), "safety_factor": sf},
        "recommended_min_vias": min_vias,
    }
    out.update(extra)
    return out


def calc_route_path(
    x1_mm,
    y1_mm,
    x2_mm,
    y2_mm,
    exit_dir_a="auto",
    exit_dir_b="auto",
    pad_a_exit_mm=None,
    pad_b_exit_mm=None,
    chamfer_mm=None,
    const=None,
):
    """生成标准 PCB 正交+45°短切角走线顶点（含焊盘边正中正交直出与进入，零锐角零直角）。"""
    rcfg = (const or load_const())["route_path"]
    for nm, val in (("x1_mm", x1_mm), ("y1_mm", y1_mm), ("x2_mm", x2_mm), ("y2_mm", y2_mm)):
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
            raise ValueError(f"{nm} 必须为有限数")
    def_exit = float(rcfg["default_pad_exit_mm"])
    def_ch = float(rcfg["default_chamfer_mm"])
    ch_ratio = float(rcfg["chamfer_max_seg_ratio"])
    ortho_tol = float(rcfg["ortho_tol_deg"])
    ea = _nonneg(def_exit if pad_a_exit_mm is None else pad_a_exit_mm, "pad_a_exit_mm")
    eb = _nonneg(def_exit if pad_b_exit_mm is None else pad_b_exit_mm, "pad_b_exit_mm")
    ch_req = _nonneg(def_ch if chamfer_mm is None else chamfer_mm, "chamfer_mm")
    valid_dirs = ("auto", "+x", "-x", "+y", "-y")
    if exit_dir_a not in valid_dirs or exit_dir_b not in valid_dirs:
        raise ValueError(f"exit_dir 仅支持 {valid_dirs}")
    dx_tot, dy_tot = float(x2_mm) - float(x1_mm), float(y2_mm) - float(y1_mm)
    if math.hypot(dx_tot, dy_tot) < 1e-6:
        raise ValueError("起点与终点重合，无需生成走线")

    dir_vec = {"+x": (1.0, 0.0), "-x": (-1.0, 0.0), "+y": (0.0, 1.0), "-y": (0.0, -1.0)}
    if exit_dir_a == "auto":
        exit_dir_a = ("+x" if dx_tot >= 0 else "-x") if abs(dx_tot) >= abs(dy_tot) else ("+y" if dy_tot >= 0 else "-y")
    if exit_dir_b == "auto":
        exit_dir_b = ("-x" if dx_tot >= 0 else "+x") if abs(dx_tot) >= abs(dy_tot) else ("-y" if dy_tot >= 0 else "+y")

    vx_a, vy_a = dir_vec[exit_dir_a]
    vx_b, vy_b = dir_vec[exit_dir_b]
    p0 = (float(x1_mm), float(y1_mm))
    p1 = (p0[0] + vx_a * ea, p0[1] + vy_a * ea)
    p_end = (float(x2_mm), float(y2_mm))
    p_pre = (p_end[0] + vx_b * eb, p_end[1] + vy_b * eb)

    # 先构建纯正交折线 p0 -> p1 -> ... -> p_pre -> p_end，再把内部 90° 拐角倒 45° 短切角
    dx, dy = p_pre[0] - p1[0], p_pre[1] - p1[1]
    raw_pts = [p0, p1]
    if abs(dx) > 1e-6 and abs(dy) > 1e-6:
        if vx_a != 0.0 and vy_b != 0.0:
            raw_pts.append((p_pre[0], p1[1]))
        elif vy_a != 0.0 and vx_b != 0.0:
            raw_pts.append((p1[0], p_pre[1]))
        elif vx_a != 0.0:
            mid_x = (p1[0] + p_pre[0]) / 2
            raw_pts.extend([(mid_x, p1[1]), (mid_x, p_pre[1])])
        else:
            mid_y = (p1[1] + p_pre[1]) / 2
            raw_pts.extend([(p1[0], mid_y), (p_pre[0], mid_y)])
    raw_pts.extend([p_pre, p_end])

    # 去重与共线合并
    pts = [raw_pts[0]]
    for pt in raw_pts[1:]:
        if math.hypot(pt[0] - pts[-1][0], pt[1] - pts[-1][1]) > 1e-6:
            pts.append(pt)
    merged = [pts[0]]
    for i in range(1, len(pts) - 1):
        ax, ay = merged[-1]
        bx, by = pts[i]
        cx, cy = pts[i + 1]
        cross = (bx - ax) * (cy - by) - (by - ay) * (cx - bx)
        dot = (bx - ax) * (cx - bx) + (by - ay) * (cy - by)
        if abs(cross) <= 1e-6 and dot > 0:
            continue
        merged.append(pts[i])
    merged.append(pts[-1])

    # 对每个内部 90° 拐角做 45° 短切角（绝不侵入起止焊盘直出段，除非空间不足则自动缩减切角）
    out_pts = [merged[0]]
    for i in range(1, len(merged) - 1):
        prev_pt = out_pts[-1]
        cur = merged[i]
        nxt = merged[i + 1]
        d1 = math.hypot(cur[0] - prev_pt[0], cur[1] - prev_pt[1])
        d2 = math.hypot(nxt[0] - cur[0], nxt[1] - cur[1])
        u1x, u1y = (prev_pt[0] - cur[0]) / d1, (prev_pt[1] - cur[1]) / d1
        u2x, u2y = (nxt[0] - cur[0]) / d2, (nxt[1] - cur[1]) / d2
        dot = max(-1.0, min(1.0, u1x * u2x + u1y * u2y))
        ang = math.degrees(math.acos(dot))
        if abs(ang - 90) <= ortho_tol and ch_req > 0.0:
            c_lim = min(ch_req, d1 * ch_ratio, d2 * ch_ratio)
            if c_lim > 1e-4:
                out_pts.append((cur[0] + u1x * c_lim, cur[1] + u1y * c_lim))
                out_pts.append((cur[0] + u2x * c_lim, cur[1] + u2y * c_lim))
                continue
        out_pts.append(cur)
    out_pts.append(merged[-1])

    segs_mm = []
    segs_mil = []
    total_len = 0.0
    for i in range(len(out_pts) - 1):
        a, b = out_pts[i], out_pts[i + 1]
        seg_l = math.hypot(b[0] - a[0], b[1] - a[1])
        if seg_l <= 1e-6:
            continue
        total_len += seg_l
        segs_mm.append([round(a[0], 4), round(a[1], 4), round(b[0], 4), round(b[1], 4)])
        segs_mil.append([round(a[0] / 0.0254, 2), round(a[1] / 0.0254, 2), round(b[0] / 0.0254, 2), round(b[1] / 0.0254, 2)])

    return {
        "calc": "route_path",
        "status": "PASS",
        "inputs": {
            "start_mm": [round(p0[0], 4), round(p0[1], 4)],
            "end_mm": [round(p_end[0], 4), round(p_end[1], 4)],
            "exit_dir_a": exit_dir_a,
            "exit_dir_b": exit_dir_b,
            "pad_a_exit_mm": ea,
            "pad_b_exit_mm": eb,
            "chamfer_mm": ch_req,
        },
        "total_length_mm": round(total_len, 3),
        "segment_count": len(segs_mm),
        "points_mm": [[round(x, 4), round(y, 4)] for x, y in out_pts],
        "points_mil": [[round(x / 0.0254, 2), round(y / 0.0254, 2)] for x, y in out_pts],
        "segments_mm": segs_mm,
        "segments_mil": segs_mil,
    }


def calc_bulk_cap(i_peak_a, duration_us, cap_uf, esr_ohm=0.0, max_drop_v=None):
    """瞬态峰值脉冲电流下的本地储能电容压降核算：ΔV = I*Δt/C + I*ESR。"""
    ipk = _pos(i_peak_a, "i_peak_a")
    dt_s = _pos(duration_us, "duration_us") * 1e-6
    c_f = _pos(cap_uf, "cap_uf") * 1e-6
    esr = _nonneg(esr_ohm, "esr_ohm")
    dv_cap = (ipk * dt_s) / c_f
    dv_esr = ipk * esr
    dv_total = dv_cap + dv_esr
    status = "PASS"
    violation = None
    out = {
        "calc": "bulk_cap",
        "status": status,
        "inputs": {"i_peak_a": ipk, "duration_us": float(duration_us), "cap_uf": float(cap_uf), "esr_ohm": esr},
        "dv_cap_v": round(dv_cap, 5),
        "dv_esr_v": round(dv_esr, 5),
        "dv_total_v": round(dv_total, 5),
        "dc_bias_note": "若采用 MLCC 陶瓷电容，cap_uf 须填直流偏压(DC Bias)折减后的有效容值，切勿直接填标称容值",
    }
    if max_drop_v is not None:
        vlim = _pos(max_drop_v, "max_drop_v")
        out["inputs"]["max_drop_v"] = vlim
        if dv_total > vlim:
            out["status"] = "BLOCK"
            out["violation"] = f"瞬态总压降 {dv_total:.4f}V 超过允许上限 {vlim:.4f}V（请加大有效储能容值或降低 ESR）"
            min_c_uf = None
            rem_v = vlim - dv_esr
            if rem_v > 0.0:
                min_c_uf = round(((ipk * dt_s) / rem_v) * 1_000_000, 2)
            out["recommended_min_effective_cap_uf"] = min_c_uf
    return out


def calc_clearance(voltage_peak_v, coating="coated", actual_gap_mm=None, const=None):
    """IPC-2221B 电气间隙查表（外部涂覆阻焊 B4 / 未涂覆 B2 / 内层 B1）与高压安规升级提示。"""
    cfg = (const or load_const())["clearance_ipc2221b"]
    vp = _nonneg(voltage_peak_v, "voltage_peak_v")
    if coating not in ("coated", "uncoated", "internal"):
        raise ValueError("coating 必须为 coated / uncoated / internal")
    tiers = cfg["tiers"]
    key = f"{coating}_mm"
    req_mm = None
    matched_tier = None
    for t in tiers:
        if vp <= float(t["max_v"]):
            req_mm = float(t[key])
            matched_tier = float(t["max_v"])
            break
    hv_expert = vp > float(cfg["high_voltage_dc_v"])
    if req_mm is None:
        raise ValueError(f"峰值电压 {vp}V 超出 IPC-2221B 基础查表上限 {tiers[-1]['max_v']}V，必须交安规工程师按 IEC 62368/60664 专项核算")
    status = "PASS"
    violation = None
    if actual_gap_mm is not None:
        ag = _nonneg(actual_gap_mm, "actual_gap_mm")
        if ag < req_mm:
            status = "BLOCK"
            violation = f"实测电气间隙 {ag:.3f}mm < IPC-2221B ({coating}) 要求 {req_mm:.3f}mm"
    out = {
        "calc": "clearance",
        "model": "IPC-2221B-Table-6-1",
        "status": status,
        "inputs": {"voltage_peak_v": vp, "coating": coating},
        "matched_tier_max_v": matched_tier,
        "min_clearance_mm": req_mm,
        "high_voltage_expert_required": hv_expert,
    }
    if actual_gap_mm is not None:
        out["inputs"]["actual_gap_mm"] = float(actual_gap_mm)
    if hv_expert:
        out["safety_warning"] = f"峰值电压 {vp}V > {cfg['high_voltage_dc_v']}V DC 安全特低电压界限：须触发人工安规专家签审并核对爬电距离/污染等级/加强绝缘"
    if violation:
        out["violation"] = violation
    return out


def calc_mov_check(vac_nom_v, mov_vac_max_v, tol_pct=None, mov_v1ma_min_v=None, interlock=False, const=None):
    """交流压敏电阻(MOV)持续耐压与峰值击穿校验（防 210VAC 误用至 220VAC 等热失控起火隐患）。"""
    cfg = (const or load_const())["mov"]
    vn = _pos(vac_nom_v, "vac_nom_v")
    vm = _pos(mov_vac_max_v, "mov_vac_max_v")
    tol = float(cfg["default_ac_tol_pct"]) if tol_pct is None else _nonneg(tol_pct, "tol_pct")
    vac_worst = vn * (1 + tol / 100)
    v_peak_worst = vac_worst * math.sqrt(2)
    req_vac = vn * float(cfg["min_vac_margin_ratio"])
    violations = []
    warnings = []
    if vm <= vac_worst:
        violations.append(
            f"MOV 最大持续交流电压 {vm:.1f}VAC <= 最坏电网电压 {vac_worst:.1f}VAC({vn:.0f}V+{tol:.0f}%)，存在持续导通热失控起火风险"
        )
    elif vm < req_vac:
        warnings.append(
            f"MOV 持续耐压裕量偏紧：{vm:.1f}VAC < 推荐 {req_vac:.1f}VAC({cfg['min_vac_margin_ratio']}x 标称)"
        )
    if mov_v1ma_min_v is not None:
        v1 = _pos(mov_v1ma_min_v, "mov_v1ma_min_v")
        if v1 <= v_peak_worst:
            violations.append(
                f"MOV 最小压敏电压 V1mA(min)={v1:.1f}V <= 最坏交流峰值 {v_peak_worst:.1f}V，将直接击穿发热"
            )
        elif v1 < v_peak_worst * float(cfg["min_v1ma_peak_ratio"]):
            warnings.append(f"MOV V1mA(min)={v1:.1f}V 距交流峰值 {v_peak_worst:.1f}V 裕量不足")
    if interlock:
        warnings.append("安全联锁触点跨接 MOV 警示：MOV 老化常见失效模式为短路，存在旁路触点导致安全联锁无法断开的风险，须安规专家签审")
    status = "BLOCK" if violations else ("WARN" if warnings else "PASS")
    out = {
        "calc": "mov_check",
        "status": status,
        "inputs": {"vac_nom_v": vn, "tol_pct": tol, "mov_vac_max_v": vm, "interlock": bool(interlock)},
        "vac_worst_v": round(vac_worst, 2),
        "v_peak_worst_v": round(v_peak_worst, 2),
        "recommended_mov_vac_min_v": round(req_vac, 2),
    }
    if mov_v1ma_min_v is not None:
        out["inputs"]["mov_v1ma_min_v"] = float(mov_v1ma_min_v)
    if violations:
        out["violations"] = violations
    if warnings:
        out["warnings"] = warnings
    return out


def calc_pptc_chain(iload_a, pptc_ihold_a, pptc_itrip_a=None, tamb_c=None, derate_factor=None, diode_if_a=None, const=None):
    """PPTC 高温保持电流温降 + 上游 PPTC 与下游串联防反接二极管耐流配合校核。"""
    cfg = (const or load_const())["pptc"]
    il = _pos(iload_a, "iload_a")
    ih = _pos(pptc_ihold_a, "pptc_ihold_a")
    ref_t = float(cfg["ref_temp_c"])
    ta = ref_t if tamb_c is None else float(tamb_c)
    if derate_factor is not None:
        df = _pos(derate_factor, "derate_factor")
        if df > 1.0:
            raise ValueError("derate_factor 必须 <= 1.0")
    else:
        df = max(float(cfg["min_derate_floor"]), 1.0 - max(0.0, ta - ref_t) * float(cfg["derate_per_c_above_ref"]))
    ihold_hot = ih * df
    violations = []
    warnings = []
    if ihold_hot <= il:
        violations.append(
            f"高温({ta:.0f}°C)折减后 PPTC 保持电流 {ihold_hot:.3f}A <= 负载电流 {il:.3f}A，满载将误跳闸"
        )
    elif ihold_hot < il * float(cfg["min_ihold_margin_ratio"]):
        warnings.append(
            f"PPTC 高温保持电流裕量偏紧：{ihold_hot:.3f}A < {cfg['min_ihold_margin_ratio']}x 负载({il * cfg['min_ihold_margin_ratio']:.3f}A)"
        )
    if diode_if_a is not None:
        dif = _pos(diode_if_a, "diode_if_a")
        if pptc_itrip_a is not None:
            it = _pos(pptc_itrip_a, "pptc_itrip_a")
            if dif <= it:
                violations.append(
                    f"串联防反接二极管额定电流 IF={dif:.2f}A <= PPTC 跳闸电流 Itrip={it:.2f}A，下游短路时二极管可能先于 PPTC 烧毁"
                )
            elif dif < it * float(cfg["min_diode_itrip_ratio"]):
                warnings.append(f"防反接二极管 IF={dif:.2f}A 相对 PPTC Itrip={it:.2f}A 裕量偏紧")
        elif dif <= il:
            violations.append(f"串联二极管额定电流 IF={dif:.2f}A <= 负载电流 {il:.2f}A")
    status = "BLOCK" if violations else ("WARN" if warnings else "PASS")
    out = {
        "calc": "pptc_chain",
        "status": status,
        "inputs": {"iload_a": il, "pptc_ihold_a": ih, "tamb_c": ta},
        "derate_factor": round(df, 3),
        "ihold_hot_a": round(ihold_hot, 4),
    }
    if pptc_itrip_a is not None:
        out["inputs"]["pptc_itrip_a"] = float(pptc_itrip_a)
    if diode_if_a is not None:
        out["inputs"]["diode_if_a"] = float(diode_if_a)
    if violations:
        out["violations"] = violations
    if warnings:
        out["warnings"] = warnings
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="通用硬件工程确定性物理计算器（JSON 输出，零裸阈值）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("trace-width", help="IPC-2221 载流线宽 + 选填线长压降(IR Drop)计算")
    p.add_argument("--current", type=float, required=True, help="电流(A)")
    p.add_argument("--temp-rise", type=float, required=True, help="允许温升(°C)")
    p.add_argument("--copper-oz", type=float, required=True, help="铜厚(oz)")
    p.add_argument("--layer", choices=("external", "internal"), default="external")
    p.add_argument("--length-mm", type=float, default=None, help="走线长度(mm)，填则计算直流电阻与压降")
    p.add_argument("--round-trip", action="store_true", help="按往返双程(2x length_mm)计算去程+回流总压降")
    p.add_argument("--max-drop-v", type=float, default=None, help="允许最大压降(V)，填则输出温升/压降联合推荐线宽")
    p.add_argument("--tamb", type=float, default=None, help="环境温度(°C)，默认 20°C")
    p.add_argument("--actual-width-mm", type=float, default=None, help="实绘线宽(mm)，低于推荐最小线宽则 BLOCK")

    p = sub.add_parser("fanout-gap", help="密脚扇出局部几何净距(bend/via/lane，单位 mm)")
    p.add_argument("--kind", choices=("bend", "via", "lane"), required=True)
    p.add_argument("--x", type=float, required=True, help="pitch(bend) / dx(via) / 孔线中心距(lane)")
    p.add_argument("--y", type=float, required=True, help="外侧错位(bend) / dy(via) / 线宽(lane)")
    p.add_argument("--width", type=float, required=True, help="线宽(bend) 或过孔焊盘外径(via/lane)")
    p.add_argument("--gap", type=float, required=True, help="工程要求最小铜净距(mm)")

    p = sub.add_parser("i2c-pullup", help="I2C 总线上拉电阻区间(Rp_min ~ Rp_max)")
    p.add_argument("--vdd", type=float, required=True, help="总线供电电压(V)")
    p.add_argument("--cb-pf", type=float, required=True, help="总线总电容(pF)")
    p.add_argument("--mode", choices=("standard", "fast", "fast_plus"), default="fast")
    p.add_argument("--tr-ns", type=float, default=None, help="自定义最大允许上升时间(ns)")
    p.add_argument("--vol", type=float, default=None, help="低电平上限 VOL(V)")
    p.add_argument("--iol-ma", type=float, default=None, help="低电平灌电流 IOL(mA)")
    p.add_argument("--existing-pullup-ohm", type=float, default=None, help="外接子板/模块已有上拉电阻(Ω)")
    p.add_argument("--added-pullup-ohm", type=float, default=None, help="本板拟加上拉电阻(Ω)")

    p = sub.add_parser("ldo-thermal", help="LDO 功耗与结温裕量计算")
    p.add_argument("--vin", type=float, required=True)
    p.add_argument("--vout", type=float, required=True)
    p.add_argument("--iload", type=float, required=True)
    p.add_argument("--rja", type=float, required=True, help="热阻 RθJA (°C/W)")
    p.add_argument("--tamb", type=float, required=True, help="最高环温 (°C)")
    p.add_argument("--tj-max", type=float, default=None)
    p.add_argument("--vdropout", type=float, default=None, help="最小压差 Vdropout (V)")
    p.add_argument("--iq-ma", type=float, default=None, help="静态电流 Iq (mA)")

    p = sub.add_parser("divider", help="分压电阻正向/反向求解")
    p.add_argument("--vin", type=float)
    p.add_argument("--r-top", type=float)
    p.add_argument("--r-bot", type=float, required=True)
    p.add_argument("--target-vout", type=float)
    p.add_argument("--vref", type=float)

    p = sub.add_parser("buck-inductor", help="Buck 电感量、Irms/Cin纹波/ton_min 与 Isat 估算")
    p.add_argument("--vin-max", type=float, required=True)
    p.add_argument("--vout", type=float, required=True)
    p.add_argument("--iout", type=float, required=True)
    p.add_argument("--fsw-khz", type=float, required=True)
    p.add_argument("--ripple-ratio", type=float, default=None)
    p.add_argument("--ilim-max", type=float, default=None, help="IC 最大峰值限流点 ILIM(max) (A)，防短路电感饱和")
    p.add_argument("--ton-min-ic-ns", type=float, default=None, help="IC 最小导通时间规格(ns)")

    p = sub.add_parser("boost-inductor", help="Boost 升压电感量、输入平均/峰值/Irms、Cout纹波与 Isat 估算")
    p.add_argument("--vin-min", type=float, required=True, help="最低输入电压(V，升压最坏电流角点)")
    p.add_argument("--vout", type=float, required=True)
    p.add_argument("--iout", type=float, required=True)
    p.add_argument("--fsw-khz", type=float, required=True)
    p.add_argument("--efficiency", type=float, default=None, help="预计转换效率(0~1，默认 0.88)")
    p.add_argument("--ripple-ratio", type=float, default=None)
    p.add_argument("--ilim-max", type=float, default=None, help="IC 最大峰值限流点 ILIM(max) (A)")

    p = sub.add_parser("rc-filter", help="RC 截止频率与上升时间")
    p.add_argument("--r-ohm", type=float, required=True)
    p.add_argument("--c-nf", type=float, required=True)

    p = sub.add_parser("esd-backfeed", help="跨电源域 ESD 倒灌电流与断电域顶起核算")
    p.add_argument("--v-high", type=float, required=True)
    p.add_argument("--v-low", type=float, required=True)
    p.add_argument("--r-series", type=float, required=True)
    p.add_argument("--vf", type=float, default=None)
    p.add_argument("--limit-ma", type=float, default=None)
    p.add_argument("--vlow-load-ma", type=float, default=None, help="低压/断电域静态泄放负载电流(mA)")

    p = sub.add_parser("tvs-chain", help="TVS 钳位链不等式与裕量/低温漂校验")
    p.add_argument("--vin-max", type=float, required=True)
    p.add_argument("--vrwm", type=float, required=True)
    p.add_argument("--vbr-min", type=float, required=True)
    p.add_argument("--vc-max", type=float, required=True)
    p.add_argument("--ic-abs-max", type=float, required=True)

    p = sub.add_parser("crystal-cl", help="晶振负载电容与起振负阻裕量核算")
    p.add_argument("--c1-pf", type=float)
    p.add_argument("--c2-pf", type=float)
    p.add_argument("--target-cl-pf", type=float)
    p.add_argument("--c-stray-pf", type=float, default=None)
    p.add_argument("--esr-ohm", type=float, default=None, help="晶振最大等效串联电阻 ESR (Ω)")
    p.add_argument("--freq-mhz", type=float, default=None, help="晶振标称频率 (MHz)")
    p.add_argument("--c0-pf", type=float, default=None, help="晶振并联静电容 C0 (pF)")
    p.add_argument("--gm-ma-per-v", type=float, default=None, help="MCU 振荡器跨导 gm (mA/V)")

    p = sub.add_parser("via-current", help="大电流换层并联过孔数估算")
    p.add_argument("--current", type=float, required=True)
    p.add_argument("--per-via", type=float, default=None, help="自定义单孔载流(A)")
    p.add_argument("--drill-mm", type=float, default=None, help="过孔钻径(mm)，传则按孔壁铜截面积物理估算单孔载流")
    p.add_argument("--plating-um", type=float, default=None, help="孔壁镀铜厚度(um)，默认 20um")
    p.add_argument("--temp-rise", type=float, default=None, help="允许温升(°C)，默认 10°C")
    p.add_argument("--barrel-model", choices=("external", "internal"), default="external", help="孔壁热模型：external(两端连铜皮，默认) / internal(孤立或密排簇偏保守)")

    p = sub.add_parser("route-path", help="生成标准 PCB 正交+45°短切角走线顶点（含焊盘正中直出，零锐角零直角）")
    p.add_argument("--x1", type=float, required=True, help="起点焊盘中心 X (mm)")
    p.add_argument("--y1", type=float, required=True, help="起点焊盘中心 Y (mm)")
    p.add_argument("--x2", type=float, required=True, help="终点焊盘中心 X (mm)")
    p.add_argument("--y2", type=float, required=True, help="终点焊盘中心 Y (mm)")
    p.add_argument("--exit-a", choices=("auto", "+x", "-x", "+y", "-y"), default="auto", help="起点出线轴向")
    p.add_argument("--exit-b", choices=("auto", "+x", "-x", "+y", "-y"), default="auto", help="终点进线轴向（从终点向外方向）")
    p.add_argument("--pad-a-exit", type=float, default=None, help="起点焊盘轴向直出距离(mm，默认从 constants 读取)")
    p.add_argument("--pad-b-exit", type=float, default=None, help="终点焊盘轴向直出距离(mm，默认从 constants 读取)")
    p.add_argument("--chamfer", type=float, default=None, help="拐角 45° 切角尺寸(mm，默认从 constants 读取)")

    p = sub.add_parser("bulk-cap", help="瞬态脉冲电流本地储能电容压降核算")
    p.add_argument("--i-peak", type=float, required=True, help="瞬态峰值电流(A)")
    p.add_argument("--duration-us", type=float, required=True, help="脉冲持续时间(us)")
    p.add_argument("--cap-uf", type=float, required=True, help="有效储能电容(uF，MLCC须填直流偏压后值)")
    p.add_argument("--esr-ohm", type=float, default=0.0, help="电容等效串联电阻 ESR(Ω)")
    p.add_argument("--max-drop-v", type=float, default=None, help="允许最大瞬态压降(V)")

    p = sub.add_parser("clearance", help="IPC-2221B 中压/高压电气间隙查表")
    p.add_argument("--voltage-peak", type=float, required=True, help="导体间峰值电压(V)")
    p.add_argument("--coating", choices=("coated", "uncoated", "internal"), default="coated")
    p.add_argument("--actual-gap-mm", type=float, default=None, help="实测间距(mm)，低于标准则 BLOCK")

    p = sub.add_parser("mov-check", help="交流压敏电阻(MOV)持续耐压与峰值击穿校核")
    p.add_argument("--vac-nom", type=float, required=True, help="标称交流有效值电压(V RMS，如 220)")
    p.add_argument("--mov-vac-max", type=float, required=True, help="MOV 最大持续交流工作电压(V RMS)")
    p.add_argument("--tol-pct", type=float, default=None, help="电网正向波动百分比(默认 10)")
    p.add_argument("--mov-v1ma-min", type=float, default=None, help="MOV 最小压敏电压 V1mA(min) (V)")
    p.add_argument("--interlock", action="store_true", help="是否跨接于安全联锁触点（附加短路旁路警示）")

    p = sub.add_parser("pptc-chain", help="PPTC 高温温降与串联防反接二极管耐流配合校核")
    p.add_argument("--iload", type=float, required=True, help="最坏稳态负载电流(A)")
    p.add_argument("--pptc-ihold", type=float, required=True, help="PPTC 25°C 标称保持电流 Ihold(A)")
    p.add_argument("--pptc-itrip", type=float, default=None, help="PPTC 25°C 跳闸电流 Itrip(A)")
    p.add_argument("--tamb", type=float, default=None, help="最高工作环温(°C，默认 25)")
    p.add_argument("--derate-factor", type=float, default=None, help="可选：原厂手册实查温降系数(0~1)")
    p.add_argument("--diode-if", type=float, default=None, help="可选：串联防反接二极管平均正向电流 IF(A)")

    a = ap.parse_args(argv)
    try:
        if a.cmd == "trace-width":
            res = calc_trace_width(
                a.current, a.temp_rise, a.copper_oz, a.layer,
                a.length_mm, a.max_drop_v, a.tamb, a.round_trip, a.actual_width_mm,
            )
        elif a.cmd == "fanout-gap":
            res = calc_fanout_gap(a.kind, a.x, a.y, a.width, a.gap)
        elif a.cmd == "i2c-pullup":
            res = calc_i2c_pullup(
                a.vdd, a.cb_pf, a.mode, a.tr_ns, a.vol, a.iol_ma,
                a.existing_pullup_ohm, a.added_pullup_ohm,
            )
        elif a.cmd == "ldo-thermal":
            res = calc_ldo_thermal(a.vin, a.vout, a.iload, a.rja, a.tamb, a.tj_max, a.vdropout, a.iq_ma)
        elif a.cmd == "divider":
            res = calc_divider(a.vin, a.r_top, a.r_bot, a.target_vout, a.vref)
        elif a.cmd == "buck-inductor":
            res = calc_buck_inductor(
                a.vin_max, a.vout, a.iout, a.fsw_khz, a.ripple_ratio, a.ilim_max, a.ton_min_ic_ns,
            )
        elif a.cmd == "boost-inductor":
            res = calc_boost_inductor(
                a.vin_min, a.vout, a.iout, a.fsw_khz, a.efficiency, a.ripple_ratio, a.ilim_max,
            )
        elif a.cmd == "rc-filter":
            res = calc_rc_filter(a.r_ohm, a.c_nf)
        elif a.cmd == "esd-backfeed":
            res = calc_esd_backfeed(a.v_high, a.v_low, a.r_series, a.vf, a.limit_ma, a.vlow_load_ma)
        elif a.cmd == "tvs-chain":
            res = calc_tvs_chain(a.vin_max, a.vrwm, a.vbr_min, a.vc_max, a.ic_abs_max)
        elif a.cmd == "crystal-cl":
            res = calc_crystal_cl(
                a.c1_pf, a.c2_pf, a.target_cl_pf, a.c_stray_pf,
                a.esr_ohm, a.freq_mhz, a.c0_pf, a.gm_ma_per_v,
            )
        elif a.cmd == "via-current":
            res = calc_via_current(a.current, a.per_via, a.drill_mm, a.plating_um, a.temp_rise, a.barrel_model)
        elif a.cmd == "route-path":
            res = calc_route_path(a.x1, a.y1, a.x2, a.y2, a.exit_a, a.exit_b, a.pad_a_exit, a.pad_b_exit, a.chamfer)
        elif a.cmd == "bulk-cap":
            res = calc_bulk_cap(a.i_peak, a.duration_us, a.cap_uf, a.esr_ohm, a.max_drop_v)
        elif a.cmd == "clearance":
            res = calc_clearance(a.voltage_peak, a.coating, a.actual_gap_mm)
        elif a.cmd == "mov-check":
            res = calc_mov_check(a.vac_nom, a.mov_vac_max, a.tol_pct, a.mov_v1ma_min, a.interlock)
        else:
            res = calc_pptc_chain(a.iload, a.pptc_ihold, a.pptc_itrip, a.tamb, a.derate_factor, a.diode_if)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1 if res.get("status") == "BLOCK" else 0
    except (ValueError, TypeError, KeyError, OSError, json.JSONDecodeError) as e:
        print(f"BLOCKED: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.exit(main())
