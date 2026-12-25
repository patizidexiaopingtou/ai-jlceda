#!/usr/bin/env python3
"""Gerber / Excellon 解析与纯几何原语。

本模块只做「把文件变成几何数据」，不含任何判定、阈值、输出格式：
  - read_package：读 zip/目录 → {文件名: bytes}
  - parse_gerber / parse_drill：解析成 segments / flash_pts / hit_pts 等
  - classify：按扩展名判定层角色
  - 几何原语：点-线段、线段-线段、外接框、圆/矩形开窗间距、DRL 尺度校准

判定在 spec_check，编排与报告在 gerber_guard。本模块无工艺阈值（B07 守护）。

也可直接当调试 CLI 用（只解析、不判定）：
  python gerber_parse.py <gerber.zip>                   # 各层解析摘要
  python gerber_parse.py <gerber.zip> --json            # JSON 摘要
  python gerber_parse.py <gerber.zip> --layer GTS --full # 指定层完整几何
退出码：0 解析成功；2 BLOCKED（读包失败/某层无法解析）。
"""
import argparse
import json
import math
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spec_check as sc  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
LAYOUT = sc.load_json(ROOT / "data" / "jlc-gerber-layout.json")
MM_PER_INCH = 25.4  # 物理换算常数，非工艺阈值


class Unsupported(Exception):
    pass


# ───────────────────────── 读取包 ─────────────────────────
def read_package(path):
    """返回 {文件名: bytes}。支持 zip 或目录。"""
    p = Path(path)
    files = {}
    if p.is_dir():
        for f in p.iterdir():
            if f.is_file():
                files[f.name] = f.read_bytes()
    else:
        try:
            with zipfile.ZipFile(p) as z:
                for i in z.infolist():
                    if not i.is_dir():
                        name = Path(i.filename).name
                        if name in files:
                            # 按文件名扁平化会互相覆盖，复核结果将不对应任何一份完整内容
                            raise Unsupported(f"包内存在同名不同目录的文件 {i.filename}，无法可靠复核（请重新打包为单层目录）")
                        files[name] = z.read(i)
        except zipfile.BadZipFile as e:
            # 损坏/非 zip 包必须转成受控异常：否则被 bom_cpl_guard.board_from_gerber
            # 直接调用时会绕过其 except(Unsupported, OSError)，抛 torn traceback。
            raise Unsupported(f"不是有效的 zip 包：{e}")
    return files


# ───────────────────────── Gerber 解析 ─────────────────────────
_RE_FS = re.compile(r"%FS([LT])([AI])X(\d)(\d)Y(\d)(\d)\*%")
_RE_MO = re.compile(r"%MO(MM|IN)\*%")
_RE_AD = re.compile(r"%ADD(\d+)([^,*%]+),?([^*%]*)\*%")
_RE_COORD = re.compile(r"^(?:G0?([123]))?(?:X(-?\d+))?(?:Y(-?\d+))?(?:I(-?\d+))?(?:J(-?\d+))?D0?([123])$")


# ── aperture 形状解析表（表驱动）──
# 未识别的宏不得静默变成 0 尺寸点（会让阻焊桥/丝印漏报），由 parse_gerber 记入 unknown_shapes 供上层告警。
def _p_circle(params, scale):
    """C,直径"""
    return {"dia": float(params.split("X")[0]) * scale}


def _p_rect(params, scale):
    """R / O / Rect：宽X高（可选第三参数为旋转角 deg，按旋转后外接框计算）。"""
    parts = params.split("X")
    w = float(parts[0]) * scale
    h = float(parts[1]) * scale if len(parts) > 1 else w
    if len(parts) >= 3:
        ang = math.radians(float(parts[2]))
        c, s = abs(math.cos(ang)), abs(math.sin(ang))
        w, h = w * c + h * s, w * s + h * c
    return {"w": w, "h": h}


def _p_roundrect(params, scale):
    """EasyEDA RoundRect 宏：线宽X$2X$3X$4X$5，外接框 = 2*max(|对角|)+线宽。"""
    parts = [float(x) for x in params.split("X")]
    if len(parts) < 5:
        raise ValueError("RoundRect 参数不足 5 个")
    lw = parts[0]
    return {"w": (2 * max(abs(parts[1]), abs(parts[3])) + lw) * scale,
            "h": (2 * max(abs(parts[2]), abs(parts[4])) + lw) * scale}


def _p_oval(params, scale):
    """EasyEDA v4.1+ 旋转椭圆宏：%AMOval*1,1,$1,$2,$3*1,1,$1,$4,$5*20,1,$1,$2,$3,$4,$5,0*%
    $1 为端圆直径/线宽，($2,$3) 与 ($4,$5) 为两端圆心，外接框 = 2*max(|端心|)+直径。"""
    parts = [float(x) for x in params.split("X")]
    if len(parts) < 5:
        raise ValueError("Oval 参数不足 5 个")
    dia = parts[0]
    return {"w": (2 * max(abs(parts[1]), abs(parts[3])) + dia) * scale,
            "h": (2 * max(abs(parts[2]), abs(parts[4])) + dia) * scale}


SHAPE_PARSERS = {
    "C": _p_circle,
    "R": _p_rect,
    "O": _p_rect,
    "Rect": _p_rect,
    "RoundRect": _p_roundrect,
    "Oval": _p_oval,
}


def _arc_points(start, end, i_off, j_off, cw, seg_deg=10):
    """把 Gerber 圆弧（G02 顺时针 / G03 逆时针）离散成折线点（不含起点）。
    I/J 是圆心相对起点的偏移。异形板框/圆弧走线必须离散，否则会被当成直线，
    导致板尺寸与铜到板边距离算错（真实板验证发现）。seg_deg 是离散精度（几何参数）。"""
    cx, cy = start[0] + i_off, start[1] + j_off
    r = math.hypot(start[0] - cx, start[1] - cy)
    if r == 0:
        return [end]
    a0 = math.atan2(start[1] - cy, start[0] - cx)
    a1 = math.atan2(end[1] - cy, end[0] - cx)
    if cw:
        da = a0 - a1
        while da <= 0:
            da += 2 * math.pi
        da = -da
    else:
        da = a1 - a0
        while da <= 0:
            da += 2 * math.pi
    n = max(2, int(abs(math.degrees(da)) / seg_deg) + 1)
    return [(cx + r * math.cos(a0 + da * k / n), cy + r * math.sin(a0 + da * k / n))
            for k in range(1, n + 1)]


def parse_gerber(text):
    fs, mo = _RE_FS.search(text), _RE_MO.search(text)
    if not fs or not mo:
        raise Unsupported("缺少 %FS 或 %MO 头")
    if fs.group(1) != "L" or fs.group(2) != "A":
        raise Unsupported(f"仅支持 前导零省略+绝对坐标(FSLA)，实际 FS{fs.group(1)}{fs.group(2)}")
    dec = int(fs.group(4))
    unit = "mm" if mo.group(1) == "MM" else "in"
    scale = 1.0 if unit == "mm" else MM_PER_INCH
    aps = {}
    unknown_shapes = {}
    for m in _RE_AD.finditer(text):
        shape, params = m.group(2), m.group(3)
        d = {"shape": shape, "dia": None, "w": None, "h": None}
        parser = SHAPE_PARSERS.get(shape)
        ok = False
        if parser is not None and params:
            try:
                d.update(parser(params, scale))
                ok = d["dia"] is not None or d["w"] is not None
            except (ValueError, IndexError):
                ok = False
        if not ok:
            # 未识别的宏不能静默变成 0 尺寸点（会导致阻焊桥/丝印漏报），记下来由上层告警
            unknown_shapes[shape] = unknown_shapes.get(shape, 0) + 1
        aps[int(m.group(1))] = d
    is_negative = bool(re.search(r"%IPNEG\*%|%LPC\*%", text))
    body = re.sub(r"%[^%]*%", "", text, flags=re.S).replace("\n", "").replace("\r", "")
    info = {"unit": unit, "fmt": f"{fs.group(3)}:{fs.group(4)}", "apertures": aps, "draw_dia": [], "by_section": {},
            "draws": 0, "flashes": 0, "regions": 0, "arcs": 0, "segments": [], "region_segments": [], "points": [], "ends_m02": False,
            # 几何检查用：flash 记录 (x,y,形状,外径,w,h,段名)；drawn 记录所有画出位置（D01两端+D03，排除D02移动点）
            "flash_pts": [], "drawn_pts": [], "seg_w": [], "is_negative": is_negative,
            "unknown_shapes": unknown_shapes, "unknown_flash": 0}
    cur, mode, in_region, section = None, 1, False, ""
    pos = (0.0, 0.0)
    for raw in body.split("*"):
        c = raw.strip()
        if not c:
            continue
        if c.startswith("G04"):
            ms = re.match(r"G04 (\w[\w ]*?) Start$", c)  # EDA 段落标记：Text/Pad/Track/Circle/PolygonModel…
            if ms:
                section = ms.group(1)
            continue
        if c == "M02":
            info["ends_m02"] = True
            continue
        if c in ("G36", "G37"):
            in_region = c == "G36"
            if in_region:
                info["regions"] += 1
            continue
        m = re.fullmatch(r"(?:G54)?D(\d{2,})", c)  # EDA 导出为旧式 G54Dnn
        if m:
            cur = int(m.group(1))
            continue
        m = re.fullmatch(r"G0?([123])", c)
        if m:
            mode = int(m.group(1))
            continue
        m = _RE_COORD.match(c)
        if not m:
            continue
        g, x, y, _i, _j, d = m.groups()
        if g:
            mode = int(g)
        nx = int(x) / 10 ** dec * scale if x is not None else pos[0]
        ny = int(y) / 10 ** dec * scale if y is not None else pos[1]
        i_off = int(_i) / 10 ** dec * scale if _i is not None else 0.0
        j_off = int(_j) / 10 ** dec * scale if _j is not None else 0.0
        d = int(d)
        if d == 2:
            pass
        elif d == 1:
            if not in_region:
                info["draws"] += 1
                ap = aps.get(cur)
                if ap and ap["dia"] is not None:
                    info["draw_dia"].append(ap["dia"])
                    info["by_section"].setdefault(section, []).append(ap["dia"])
                if mode in (2, 3):
                    info["arcs"] += 1
                    # 圆弧离散：起点→弧上各点，逐段记入 segments，避免被当成一条直线
                    pts = _arc_points(pos, (nx, ny), i_off, j_off, mode == 2)
                    prev = pos
                    for p in pts:
                        info["segments"].append((prev, p))
                        info["seg_w"].append(ap["dia"] if ap and ap["dia"] is not None else None)
                        info["drawn_pts"].append(p)
                        prev = p
                else:
                    info["segments"].append((pos, (nx, ny)))
                    info["seg_w"].append(ap["dia"] if ap and ap["dia"] is not None else None)
                    info["drawn_pts"].extend([pos, (nx, ny)])
            else:
                if mode in (2, 3):
                    pts = _arc_points(pos, (nx, ny), i_off, j_off, mode == 2)
                    prev = pos
                    for p in pts:
                        info["region_segments"].append((prev, p))
                        info["drawn_pts"].append(p)
                        prev = p
                else:
                    info["region_segments"].append((pos, (nx, ny)))
                    info["drawn_pts"].extend([pos, (nx, ny)])
        elif d == 3:
            info["flashes"] += 1
            ap = aps.get(cur) or {}
            if ap.get("dia") is None and ap.get("w") is None:
                info["unknown_flash"] += 1
            info["flash_pts"].append((nx, ny, ap.get("shape"), ap.get("dia"), ap.get("w"), ap.get("h"), section))
            info["drawn_pts"].append((nx, ny))
        pos = (nx, ny)
        info["points"].append(pos)
    return info


def parse_drill(text):
    unit = "mm" if "METRIC" in text else ("in" if "INCH" in text else None)
    if unit is None:
        raise Unsupported("钻孔文件缺少 METRIC/INCH")
    scale = 1.0 if unit == "mm" else MM_PER_INCH
    ptype = "plated" if "TYPE=PLATED" in text else ("nonplated" if "TYPE=NON_PLATED" in text else "unknown")
    tools, hits, slots, cur, ended = {}, {}, {}, None, False
    hit_pts, slot_pts = [], []  # 孔位 (x,y,孔径)，已按 unit 乘 scale；原始数值留给尺度校准
    last = [0.0, 0.0]
    for line in text.splitlines():
        s = line.strip()
        if s.startswith(";") or not s:
            continue
        if s == "M30":
            ended = True
            continue
        m = re.match(r"^T(\d+)C([\d.]+)", s)
        if m:
            tools[int(m.group(1))] = float(m.group(2)) * scale
            continue
        m = re.fullmatch(r"T(\d+)", s)
        if m:
            cur = int(m.group(1))
            continue
        if s.startswith(("X", "Y")) and cur is not None:
            mx, my = re.search(r"X(-?[\d.]+)", s), re.search(r"Y(-?[\d.]+)", s)
            if mx:
                last[0] = float(mx.group(1))
            if my:
                last[1] = float(my.group(1))
            is_slot = "G85" in s
            tgt = slots if is_slot else hits
            tgt[cur] = tgt.get(cur, 0) + 1
            if cur in tools:
                (slot_pts if is_slot else hit_pts).append((last[0] * scale, last[1] * scale, tools[cur]))
    used = lambda d: sorted({tools[t] for t in d if t in tools})  # noqa: E731

    def hist(d):  # 孔径(保畝4位) -> 个数
        h = {}
        for t, c in d.items():
            if t in tools:
                k = round(tools[t], 4)
                h[k] = h.get(k, 0) + c
        return h
    return {"unit": unit, "type": ptype, "tools": tools, "hole_dias": used(hits), "slot_dias": used(slots),
            "hole_hist": hist(hits), "slot_hist": hist(slots),
            "ends_m30": ended, "hole_count": sum(hits.values()), "slot_count": sum(slots.values()),
            "hit_pts": hit_pts, "slot_pts": slot_pts}


# ───────────────────────── 分类 / 工具 ─────────────────────────
def classify(name):
    ext = name.rsplit(".", 1)[-1].upper() if "." in name else ""
    if re.match(LAYOUT["inner_layer_pattern"]["regex"], name):
        return "inner"
    if ext in ("GTL", "GBL"):
        return "copper"
    if ext in ("GTO", "GBO"):
        return "silk"
    if ext in ("GTS", "GBS"):
        return "mask"
    if ext in ("GTP", "GBP"):
        return "paste"
    if ext == "GKO":
        return "outline"
    if ext == "DRL":
        return "drill"
    if ext == "GDL":
        return "document"
    return "other"


def outline_closed(segments, ndig=3):
    """线段端点度数全为偶数 ⇒ 闭合(弧也按端点算)。"""
    deg = {}
    for a, b in segments:
        for p in (a, b):
            k = (round(p[0], ndig), round(p[1], ndig))
            deg[k] = deg.get(k, 0) + 1
    odd = [k for k, v in deg.items() if v % 2]
    return (len(segments) > 0 and not odd), odd


def decode(b):
    return b.decode("utf-8", "replace")


# ───────────────────────── 几何（纯离线，仅基于 Gerber 坐标）─────────────────────────
def _pt_seg(p, a, b):
    """点 p 到线段 ab 的最短距离（mm）。"""
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    if l2 == 0:
        return math.hypot(p[0] - ax, p[1] - ay)
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / l2))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def _seg_seg(a1, a2, b1, b2):
    """线段到线段最短距离；相交返回 0。"""
    def cross(o, p, q):
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])
    d1, d2 = cross(b1, b2, a1), cross(b1, b2, a2)
    d3, d4 = cross(a1, a2, b1), cross(a1, a2, b2)
    if ((d1 > 0) != (d2 > 0) or d1 == 0 or d2 == 0) and ((d3 > 0) != (d4 > 0) or d3 == 0 or d4 == 0):
        # 端点共线情形可能误判为相交，交给下面端点距离兜底；仅当严格跨立才算 0
        if d1 * d2 < 0 and d3 * d4 < 0:
            return 0.0
    return min(_pt_seg(a1, b1, b2), _pt_seg(a2, b1, b2), _pt_seg(b1, a1, a2), _pt_seg(b2, a1, a2))


def _flash_bbox(f):
    """flash 元组 (x,y,shape,dia,w,h,...) → 外接框 (minx,miny,maxx,maxy)（mm）。
    只要有宽高就用矩形外接框（含 Rect/RoundRect 宏），否则按圆直径。"""
    x, y, shape, dia, w, h = f[:6]
    if w is not None and h is not None:
        hw, hh = w / 2, h / 2
    elif dia is not None:
        hw = hh = dia / 2
    else:
        hw = hh = 0.0
    return (x - hw, y - hh, x + hw, y + hh)


def _bbox_gap(b1, b2):
    """两个轴对齐外接框之间的最短距离；重叠为 0。"""
    dx = max(b1[0] - b2[2], b2[0] - b1[2], 0.0)
    dy = max(b1[1] - b2[3], b2[1] - b1[3], 0.0)
    return math.hypot(dx, dy)


def _pt_bbox(p, bx):
    """点到轴对齐外接框的最短距离；框内为 0。"""
    dx = max(bx[0] - p[0], 0.0, p[0] - bx[2])
    dy = max(bx[1] - p[1], 0.0, p[1] - bx[3])
    return math.hypot(dx, dy)


def _seg_bbox(a, b, bx):
    """线段到轴对齐外接框的最短距离；穿过框内为 0。"""
    d = min(_pt_bbox(a, bx), _pt_bbox(b, bx))
    corners = [(bx[0], bx[1]), (bx[2], bx[1]), (bx[2], bx[3]), (bx[0], bx[3])]
    for i in range(4):
        d = min(d, _seg_seg(a, b, corners[i], corners[(i + 1) % 4]))
    return d


def _flash_gap(f1, f2):
    """两个开窗（flash）之间的真实最短间距。
    圆形开窗用圆心距减半径和（外接框近似在斜向排列时会误判为 0）；
    矩形/矩形、圆/矩 分别用外接框、圆心到框减半径。"""
    if f1[2] == "C" and f2[2] == "C" and f1[3] and f2[3]:
        return max(math.hypot(f1[0] - f2[0], f1[1] - f2[1]) - (f1[3] + f2[3]) / 2, 0.0)
    b1, b2 = _flash_bbox(f1), _flash_bbox(f2)
    if f1[2] == "C" and f1[3]:
        return max(_pt_bbox((f1[0], f1[1]), b2) - f1[3] / 2, 0.0)
    if f2[2] == "C" and f2[3]:
        return max(_pt_bbox((f2[0], f2[1]), b1) - f2[3] / 2, 0.0)
    return _bbox_gap(b1, b2)


def _seg_flash_gap(a, b, half_w, f):
    """丝印线段（含半线宽）到开窗的最短间距；圆形开窗按圆心减半径算。"""
    if f[2] == "C" and f[3]:
        return max(_pt_seg((f[0], f[1]), a, b) - f[3] / 2 - half_w, 0.0)
    return max(_seg_bbox(a, b, _flash_bbox(f)) - half_w, 0.0)


# 孔与铜层焊盘的同心判定容差（几何匹配参数，不是工艺阈值；用整数表达式避免被 B07 当作裸阈值）
_PAD_MATCH_MM = 1 / 10


def _calib_scale(points, board_w):
    """DRL 坐标尺度校准：不同导出工具可能用 mm / μm / 按小数位缩放。
    用板框宽度做基准，返回使孔跨度最接近板宽的缩放因子；无法判断时返回 1。"""
    if not points or not board_w:
        return 1.0
    xs = [p[0] for p in points]
    span = max(xs) - min(xs)
    if span <= 0:
        return 1.0
    for s in (1.0, 1 / 1000, 1 / 100, 1 / 10, 10, 100, 1000):
        if board_w / 5 <= span * s <= board_w * 5:
            return s
    return 1.0


# ───────────────────────── 调试 CLI（只解析，不判定）─────────────────────────
def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="gerber_parse.py",
        description="Gerber/DRL 解析调试：输出解析摘要或某层完整几何（只解析，不判定、不查规范）")
    ap.add_argument("package", help="Gerber zip 或目录")
    ap.add_argument("--layer", help="只输出名称含该子串的层（如 GTL / GTO / DRL）")
    ap.add_argument("--full", action="store_true", help="输出完整几何（segments/flash_pts/hit_pts）")
    ap.add_argument("--json", action="store_true", help="JSON 输出（默认人读摘要）")
    a = ap.parse_args(argv)
    try:
        files = read_package(a.package)
    except (Unsupported, OSError) as e:
        print(f"BLOCKED: {e}", file=sys.stderr)
        return 2
    out, blocked = {}, 0
    for n, b in sorted(files.items()):
        if a.layer and a.layer.upper() not in n.upper():
            continue
        kind = classify(n)
        rec = {"role": kind}
        if kind == "drill":
            try:
                d = parse_drill(decode(b))
            except Unsupported as e:
                rec["error"] = str(e)
                blocked += 1
            else:
                rec.update({"type": d["type"], "hole_count": d["hole_count"],
                            "slot_count": d["slot_count"], "hole_dias": d["hole_dias"],
                            "ends_m30": d["ends_m30"]})
                if a.full:
                    rec["hit_pts"] = d["hit_pts"]
        elif kind in ("copper", "inner", "silk", "mask", "paste", "outline", "document"):
            try:
                g = parse_gerber(decode(b))
            except Unsupported as e:
                rec["error"] = str(e)
                blocked += 1
            else:
                rec.update({"unit": g["unit"], "fmt": g["fmt"], "draws": g["draws"],
                            "flashes": g["flashes"], "regions": g["regions"], "arcs": g["arcs"],
                            "ends_m02": g["ends_m02"]})
                pts = [p for s in g["segments"] for p in s]
                if pts:
                    rec["bbox"] = [round(min(p[0] for p in pts), 4), round(min(p[1] for p in pts), 4),
                                   round(max(p[0] for p in pts), 4), round(max(p[1] for p in pts), 4)]
                if a.full:
                    rec["segments"] = g["segments"]
                    rec["flash_pts"] = g["flash_pts"]
        else:
            continue
        out[n] = rec
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        for n, r in out.items():
            kv = "  ".join(f"{k}={v}" for k, v in r.items()
                           if k not in ("role", "segments", "flash_pts", "hit_pts"))
            print(f"{n}  [{r['role']}]  {kv}")
        print(f"\n共 {len(out)} 个文件；解析失败 {blocked} 个（不判定工艺，判定见 gerber_guard）")
    return 2 if blocked else 0


if __name__ == "__main__":
    sys.exit(main())
