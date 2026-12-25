#!/usr/bin/env python3
"""BOM / 坐标(CPL) 文件独立复核 + 规范化。规则与参数全部来自 data/jlc-bom-cpl-spec.json。

check：逐条核对嘉立创官方格式规范（位号写法、数量一致、坐标单位、层、旋转、BOM↔CPL 位号集合一致、坐标极差≤板尺寸）。
normalize：把 EDA 原生导出（UTF-16 + 制表符 + 数值带 mm 后缀 + 空行）转成官方可接受的 UTF-8 逗号 CSV。

边界：不联网，因此**无法验证嘉立创元件编号(C编号)是否与型号/封装对应**——只检查格式并列出缺失项，
"错误编号比缺少编号更危险"这一条必须靠人工/下单页匹配结果核对。xls/xlsx 不解析（BLOCKED，不当作通过）。

退出码：0 声明范围内无阻断；1 存在阻断；2 BLOCKED(无法读取/不支持的格式)。
"""
import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = json.loads((ROOT / "data" / "jlc-bom-cpl-spec.json").read_text(encoding="utf-8"))
P = SPEC["params"]
RULE = {r["id"]: r for r in SPEC["rules"]}
ASCII_MAX = 127  # ASCII 码上限，用于识别中文等非 ASCII 位号（语言常量，非工艺阈值）
# 坐标列表头不得带单位（与 check_cpl 同一规则，normalize 也用它清洗，保证 normalize→check 闭环不自相矛盾）
HEADER_UNIT_PAT = re.compile(r"\s*\((?:mm|mil|in|inch)\)\s*$|\s+(?:mm|mil)$", re.I)
COORD_COLS = ("mid x", "mid y", "ref x", "ref y", "pad x", "pad y")


class Unsupported(Exception):
    pass


# ───────────────────────── 读取 ─────────────────────────
def decode_bytes(b):
    """返回 (text, encoding)。UTF-16(BOM) / UTF-8(-sig) / GBK。"""
    if b[:2] in (bytes([255, 254]), bytes([254, 255])):
        return b.decode("utf-16"), "utf-16"
    if b[:3] == bytes([239, 187, 191]):
        return b.decode("utf-8-sig"), "utf-8-sig"
    try:
        return b.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return b.decode("gbk", "replace"), "gbk"


def read_table(path):
    p = Path(path)
    if p.suffix.lower() in (".xls", ".xlsx"):
        max_cols = P.get("xls_max_columns", 12)
        rule_id = "FILE.XLS.UNSUPPORTED" if "FILE.XLS.UNSUPPORTED" in RULE else "FILE.XLS"
        raise Unsupported(f"[{rule_id}] xls/xlsx 不解析：请另存为 CSV 后再检查（官方只读首个工作表前 {max_cols} 列）")
    text, enc = decode_bytes(p.read_bytes())
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise Unsupported("文件为空")
    head = lines[0]
    delim = "\t" if head.count("\t") >= head.count(",") and "\t" in head else ","
    rows = list(csv.reader(io.StringIO("\n".join(lines)), delimiter=delim))
    header = [re.sub(r"\s+", " ", h.replace("\ufeff", "")).strip() for h in rows[0]]
    body = [[c.strip() for c in r] for r in rows[1:] if any(c.strip() for c in r)]
    return {"header": header, "rows": body, "encoding": enc, "delimiter": "TAB" if delim == "\t" else "COMMA",
            "blank_lines_removed": len(text.splitlines()) - len(lines)}


def col_index(header, name):
    low = [h.lower() for h in header]
    return low.index(name.lower()) if name.lower() in low else None


# ───────────────────────── 位号 ─────────────────────────
_RANGE = re.compile(r"^([A-Za-z_]+)(\d+)-(?:([A-Za-z_]+))?(\d+)$")


def expand_designators(cell):
    """返回 (位号列表, 问题列表)。"""
    probs, out = [], []
    bad_seps = [c for c in P["designator_separators_bad"] if c in cell]
    if bad_seps:
        probs.append(("BOM.DES.SEP", f"位号分隔符不合规 {bad_seps}: {cell[:40]!r}"))
    tokens = [t for t in re.split(r"[,\s" + re.escape("".join(P["designator_separators_bad"])) + r"]+", cell) if t]
    for t in tokens:
        m = _RANGE.match(t)
        if m:
            pre1, a, pre2, b = m.group(1), int(m.group(2)), m.group(3), int(m.group(4))
            if pre2 and pre2 != pre1:
                probs.append(("BOM.DES.RANGE", f"范围前缀不一致 {t}"))
                continue
            if a >= b:
                probs.append(("BOM.DES.RANGE", f"范围起始须小于结束 {t}"))
                continue
            out.extend(f"{pre1}{n}" for n in range(a, b + 1))
        else:
            out.append(t)
    return out, probs


def des_problems(d):
    p = []
    if len(d) > P["designator_max_len"]:
        p.append(("BOM.DES.LEN", f"位号超长({len(d)}): {d[:20]}…"))
    if any(ord(ch) > ASCII_MAX for ch in d):
        p.append(("BOM.DES.CHARS", f"位号含中文/非 ASCII 字符: {d}"))
    bad = [ch for ch in d if ch in P["designator_forbidden_chars"]]
    if bad:
        p.append(("BOM.DES.CHARS", f"位号含禁用字符 {bad}: {d}"))
    return p


# ───────────────────────── 坐标值 ─────────────────────────
_NUM = re.compile(r"^(-?\d+(?:\.\d+)?)\s*([A-Za-z]*)$")


def parse_coord(cell):
    m = _NUM.match(cell.strip())
    if not m:
        return None, None
    return float(m.group(1)), (m.group(2).lower() or None)


_DNP_PAT = re.compile(r"(?:^|[\s,;/(_-])(?:dnp|dn[im]|do\s+not\s+populate|not\s+mounted|不贴|空贴)(?:$|[\s,;/)\-_])", re.I)
_CPL_DNP_PAT = re.compile(r"(?:^|[\s,;/(_-])(?:nc|nf|nm|dnp|dn[im]|do\s+not\s+populate|not\s+mounted|不贴|空贴)(?:$|[\s,;/)\-_])", re.I)


def _bom_designator_keys(bom_path):
    """从 BOM 文件展开所有位号的大写集合（用于 --filter-cpl-by-bom 同步过滤 CPL 中的 DNP 裸焊盘行）。"""
    t = read_table(bom_path)
    di = col_index(t["header"], "Designator")
    if di is None:
        raise Unsupported("BOM 缺少必需列 Designator，无法用于过滤 CPL")
    ci = col_index(t["header"], "Comment")
    keys = set()
    for r in t["rows"]:
        ds = r[di] if di < len(r) else ""
        cm = r[ci] if ci is not None and ci < len(r) else ""
        if any(str(c).strip().lower() in P["total_row_markers"] for c in r[:2]) or (not ds and cm.lower() in P["total_row_markers"]):
            continue
        des, _probs = expand_designators(ds)
        for d in des:
            keys.add(d.upper())
    return keys


def _cpl_dnp_designators(t):
    """识别 CPL 表中 Value/Comment 疑似标注为 NC/DNP 的位号大写集合（仅用于 X.BOM_CPL.SET 辅助诊断提示）。"""
    di = col_index(t["header"], "Designator")
    if di is None:
        return set()
    check_cols = [i for nm in ("Value", "Comment") for i in (col_index(t["header"], nm),) if i is not None]
    if not check_cols:
        return set()
    out = set()
    for r in t["rows"]:
        d = (r[di] if di < len(r) else "").strip('"')
        if not d:
            continue
        if any(_CPL_DNP_PAT.search(r[i]) for i in check_cols if i < len(r) and r[i]):
            out.add(d.upper())
    return out


# ───────────────────────── 检查 ─────────────────────────
def check_bom(t, items):
    def add(rid, st, msg):
        items.append({"id": rid, "status": st, "msg": msg})

    h = t["header"]
    idx = {c: col_index(h, c) for c in P["bom_required_columns"]}
    miss = [c for c, i in idx.items() if i is None]
    if miss:
        add("BOM.COL.REQUIRED", "BLOCK", f"BOM 缺少必需列 {miss}（现有表头：{h}）")
        return None
    qi = col_index(h, "Quantity")
    ci = None
    for name in ("Supplier Part", "嘉立创元件编号", "LCSC Part", "LCSC"):
        ci = col_index(h, name)
        if ci is not None:
            break
    all_des, row_of, missing_lcsc, bad_lcsc, ambiguous, empties, totals, dnp_rows = {}, {}, [], [], [], [], [], []
    dnp_pat = _DNP_PAT
    for n, r in enumerate(t["rows"], 2):
        get = lambda i: (r[i] if i is not None and i < len(r) else "")  # noqa: E731
        cm, ds, fp = get(idx["Comment"]), get(idx["Designator"]), get(idx["Footprint"])
        if any(str(c).strip().lower() in P["total_row_markers"] for c in r[:2]) or (not ds and cm.lower() in P["total_row_markers"]):
            totals.append(n)
            continue
        if any(dnp_pat.search(str(cell)) for cell in r):
            dnp_rows.append(f"第{n}行({ds[:20]})")
        for nm, v in (("Comment", cm), ("Designator", ds), ("Footprint", fp)):
            if not v:
                empties.append(f"第{n}行 {nm}")
        des, probs = expand_designators(ds)
        for rid, msg in probs:
            add(rid, "BLOCK", f"第{n}行 {msg}")
        for d in des:
            for rid, msg in des_problems(d):
                add(rid, "BLOCK", f"第{n}行 {msg}")
            key = d.upper()
            if key in all_des:
                other = all_des[key]
                rid = "BOM.DES.DUP" if other == d else "BOM.DES.CASE_DUP"
                add(rid, "BLOCK", f"位号重复/大小写冲突 {other} 与 {d}（第{row_of[key]}行、第{n}行）")
            else:
                all_des[key] = d
                row_of[key] = n
        if qi is not None and get(qi):
            qraw = get(qi).strip()
            if re.fullmatch(r"\d+", qraw):
                q = int(qraw)
                if q != len(des):
                    add("BOM.QTY.MATCH", "BLOCK", f"第{n}行 Quantity={get(qi)} 与位号数 {len(des)} 不一致（{ds[:30]}）")
            else:
                add("BOM.QTY.MATCH", "BLOCK", f"第{n}行 Quantity 不是正整数: {get(qi)!r}")
        if re.fullmatch(r"\d+", cm):
            ambiguous.append(f"第{n}行 Comment={cm!r}")
        if ci is not None:
            lc = get(ci)
            if not lc:
                missing_lcsc.append(ds[:24])
            elif not re.match(P["lcsc_part_regex"], lc):
                bad_lcsc.append(f"第{n}行 {lc!r}")
    if empties:
        add("BOM.EMPTY.FIELD", "BLOCK", "必需字段为空：" + "；".join(empties[:8]))
    if totals:
        add("BOM.TOTAL_ROW", "WARN", f"疑似合计行：第 {totals} 行，应删除")
    if dnp_rows:
        add("BOM.DNP.NOTE", "WARN", f"检出疑似不贴件(DNP/不贴)：{'、'.join(dnp_rows[:6])}——请确认已同步从贴片 BOM 与 CPL 中移除或一致处理")
    if ambiguous:
        add("BOM.COMMENT.AMBIG", "WARN", "；".join(ambiguous[:6]))
    if ci is None:
        add("BOM.LCSC.MISSING", "WARN", "没有嘉立创元件编号列，将仅凭 Comment/Footprint 匹配")
    else:
        if missing_lcsc:
            add("BOM.LCSC.MISSING", "WARN", f"{len(missing_lcsc)} 行缺嘉立创编号：{missing_lcsc[:6]}")
        if bad_lcsc:
            add("BOM.LCSC.FORMAT", "WARN", "编号格式不是 C+数字：" + "；".join(bad_lcsc[:6]))
        add("BOM.LCSC.FORMAT", "WARN", "本工具不联网，无法核对 C 编号与型号/封装是否对应；错误编号比缺少更危险，请以下单页匹配结果为准")
    return set(all_des.values())


def check_cpl(t, items, board):
    def add(rid, st, msg):
        items.append({"id": rid, "status": st, "msg": msg})

    unit_pat = HEADER_UNIT_PAT
    h = []
    for c in t["header"]:
        if unit_pat.search(c) and c.lower().startswith(("mid", "ref", "pad")):
            add("CPL.HEADER.UNIT", "BLOCK", f"表头不得带单位: {c!r}（应写 {unit_pat.sub('', c)!r}）")
            c = unit_pat.sub("", c)  # 清洗后继续检查其余项，避免只报"缺列"误导
        h.append(c)
    idx = {c: col_index(h, c) for c in P["cpl_required_columns"]}
    miss = [c for c, i in idx.items() if i is None]
    if miss:
        add("CPL.COL.REQUIRED", "BLOCK", f"坐标文件缺少必需列 {miss}（现有表头：{h}）")
        return None
    seen, xs, ys, units, bad_layer, bad_rot, bad_num = {}, [], [], set(), [], [], []
    for n, r in enumerate(t["rows"], 2):
        g = lambda name: (r[idx[name]] if idx[name] < len(r) else "")  # noqa: E731
        d = g("Designator").strip('"')
        if not d:
            add("CPL.COL.REQUIRED", "BLOCK", f"第{n}行位号为空")
            continue
        for rid, msg in des_problems(d):
            add(rid.replace("BOM.", "CPL."), "BLOCK", f"第{n}行 {msg}")
        k = d.upper()
        if k in seen:
            add("CPL.DES.DUP", "BLOCK", f"位号重复 {seen[k]} / {d}")
        seen[k] = d
        for nm, acc in (("Mid X", xs), ("Mid Y", ys)):
            v, u = parse_coord(g(nm))
            if v is None:
                bad_num.append(f"第{n}行 {nm}={g(nm)!r}")
            else:
                acc.append(v)
                units.add(u or "mm")
                if u and u not in P["allowed_coord_units"]:
                    bad_num.append(f"第{n}行 {nm} 单位 {u!r} 不被接受")
        if g("Layer").upper() not in P["allowed_layers"]:
            bad_layer.append(f"第{n}行 {d}={g('Layer')!r}")
        rot = g("Rotation")
        m = re.fullmatch(r"-?\d+(?:\.(\d+))?", rot)
        if not m:
            bad_rot.append(f"第{n}行 {d}={rot!r}")
        elif m.group(1) and len(m.group(1)) > P["rotation_max_decimals"]:
            bad_rot.append(f"第{n}行 {d} 小数位 {len(m.group(1))} 位 > {P['rotation_max_decimals']}")
    if bad_num:
        add("CPL.UNIT.CONSIST", "BLOCK", "坐标无法解析或单位不被接受：" + "；".join(bad_num[:6]))
    if len(units) > 1:
        add("CPL.UNIT.CONSIST", "BLOCK", f"同一文件混用单位 {sorted(units)}")
    if bad_layer:
        add("CPL.LAYER", "BLOCK", "Layer 仅可为 T/B/Top/Bottom：" + "；".join(bad_layer[:6]))
    if bad_rot:
        add("CPL.ROT.NUMERIC", "BLOCK", "；".join(bad_rot[:6]))
    unit = (sorted(units)[0] if units else "mm")
    if unit == "mil" and any(parse_coord(r[idx["Mid X"]])[1] is None for r in t["rows"] if idx["Mid X"] < len(r)):
        add("CPL.UNIT.MIL_SUFFIX", "BLOCK", "单位为 mil 时数值后必须注明单位")
    if board and xs and ys:
        rx, ry = max(xs) - min(xs), max(ys) - min(ys)
        scale_mm = (25.4 / 1000) if unit == "mil" else 1.0
        rx_mm, ry_mm = rx * scale_mm, ry * scale_mm
        bw, bh = board[0], board[1]
        if rx_mm > bw or ry_mm > bh:
            add("CPL.RANGE.BOARD", "BLOCK", f"坐标极差 {rx_mm:.3f}×{ry_mm:.3f}mm 超过板尺寸 {bw}×{bh}mm（器件超出板外）")
        else:
            add("CPL.RANGE.BOARD", "PASS", f"坐标极差 {rx_mm:.3f}×{ry_mm:.3f}mm ≤ 板尺寸 {bw}×{bh}mm")
            if len(board) == 4 and board[2] is not None and board[3] is not None:
                bmin_x, bmin_y, bmax_x, bmax_y = board[2][0], board[2][1], board[3][0], board[3][1]
                cmin_x, cmax_x = min(xs) * scale_mm, max(xs) * scale_mm
                cmin_y, cmax_y = min(ys) * scale_mm, max(ys) * scale_mm
                if cmin_x < bmin_x - 1.0 or cmax_x > bmax_x + 1.0 or cmin_y < bmin_y - 1.0 or cmax_y > bmax_y + 1.0:
                    add("CPL.ORIGIN.OFFSET", "WARN",
                        f"坐标绝对范围 [{cmin_x:.2f},{cmax_x:.2f}]×[{cmin_y:.2f},{cmax_y:.2f}]mm 超出 Gerber 板框 "
                        f"[{bmin_x:.2f},{bmax_x:.2f}]×[{bmin_y:.2f},{bmax_y:.2f}]mm（请核对原点偏移或镜像导出设置）")
    elif not board:
        add("CPL.RANGE.BOARD", "WARN", "未提供板尺寸（--board-size 或 --gerber），未检查坐标极差")
    return set(seen.values())


def board_from_gerber(zp):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import gerber_guard as gg
    # 仅解析板框层(outline)提取尺寸与坐标范围，避免触发全板阻焊桥/丝印/孔环计算（大板提速千倍以上）。
    # gerber_guard.Unsupported 与本模块的 Unsupported 是两个不同的类；
    # 必须在此转译，否则坏 zip/同名冲突等会绕过 main 的 except(Unsupported, OSError) 抛 traceback。
    try:
        files = gg.read_package(zp)
        bmin, bmax = None, None
        for n, b in files.items():
            if gg.classify(n) == "outline":
                g = gg.parse_gerber(gg.decode(b))
                pts = [p for seg in g["segments"] for p in seg]
                if pts:
                    xs_o = [p[0] for p in pts]
                    ys_o = [p[1] for p in pts]
                    bmin = (min(xs_o), min(ys_o))
                    bmax = (max(xs_o), max(ys_o))
                    break
    except gg.Unsupported as e:
        raise Unsupported(str(e))
    if bmin is None or bmax is None:
        raise Unsupported("无法从 Gerber 得到板框尺寸")
    bw = round(bmax[0] - bmin[0], 4)
    bh = round(bmax[1] - bmin[1], 4)
    if bw <= 0 or bh <= 0:
        raise Unsupported("无法从 Gerber 得到板框尺寸")
    return (bw, bh, bmin, bmax)


def run_checks(bom_path, cpl_path, board=None):
    items, info = [], {}
    bom_set = cpl_set = None
    cpl_dnp_keys = set()
    for label, path in (("BOM", bom_path), ("CPL", cpl_path)):
        if not path:
            continue
        t = read_table(path)
        info[label] = {"file": str(path), "encoding": t["encoding"], "delimiter": t["delimiter"], "rows": len(t["rows"])}
        if t["encoding"] == "utf-16" or t["delimiter"] == "TAB":
            items.append({"id": "FILE.ENC.NATIVE", "status": "WARN",
                          "msg": f"{label} 为 EDA 原生格式（{t['encoding']} + {t['delimiter']}）：上传嘉立创前请先 normalize 转 UTF-8 逗号 CSV"})
        if label == "BOM":
            bom_set = check_bom(t, items)
        else:
            cpl_set = check_cpl(t, items, board)
            cpl_dnp_keys = _cpl_dnp_designators(t)
    if bom_set is not None and cpl_set is not None:
        # 跨文件比较不区分大小写（文件内的大小写冲突仍由 BOM.DES.CASE_DUP / CPL.DES.DUP 阻断）
        b_keys = {d.upper() for d in bom_set}
        c_keys = {d.upper() for d in cpl_set}
        only_b = sorted(d for d in bom_set if d.upper() not in c_keys)
        only_c = sorted(d for d in cpl_set if d.upper() not in b_keys)
        if only_b or only_c:
            dnp_only_c = [d for d in only_c if d.upper() in cpl_dnp_keys]
            hint = ""
            if dnp_only_c and not only_b:
                hint = (f"（其中疑似 NC/DNP 不贴件 {dnp_only_c[:10]}，多因 EDA 导出 BOM 排除了 addIntoBom=false 器件但 CPL 仍保留裸焊盘；"
                        "可用 normalize --bom ... --cpl ... --filter-cpl-by-bom 同步清洗 CPL）")
            items.append({"id": "X.BOM_CPL.SET", "status": "BLOCK",
                          "msg": f"BOM 与坐标位号不一致：仅 BOM 有 {only_b[:10]}；仅坐标有 {only_c[:10]}{hint}"})
        else:
            items.append({"id": "X.BOM_CPL.SET", "status": "PASS", "msg": f"BOM 与坐标位号集合一致（{len(bom_set)} 个）"})
    return items, info


# ───────────────────────── 规范化 ─────────────────────────
def _clean_header_cell(c):
    """坐标列表头不得带单位：与 check_cpl 同一规则清洗，避免 normalize 产物被自己的 check 判 BLOCK。"""
    if HEADER_UNIT_PAT.search(c) and c.lower().startswith(("mid", "ref", "pad")):
        return HEADER_UNIT_PAT.sub("", c).strip()
    return c


def _strip_unit(cell, u):
    """去掉数值末尾的单位后缀（大小写不敏感，如 1.5MM / 1.5 mm）。"""
    if not u:
        return cell.strip()
    return re.sub(rf"\s*{re.escape(u)}\s*$", "", cell.strip(), flags=re.I).strip()


def normalize(src, dst, kind, keep_designators=None):
    t = read_table(src)
    rows = t["rows"]
    out = []
    dropped = []
    if kind == "cpl":
        header = [_clean_header_cell(c) for c in t["header"]]
        coord_cols = [i for i, c in enumerate(header) if c.lower() in COORD_COLS]
        des_col = col_index(header, "Designator")
        units = set()
        for r in rows:
            for i in coord_cols:
                if i < len(r):
                    v, u = parse_coord(r[i])
                    if v is not None:
                        units.add(u or "mm")
        keep = len(units) == 1 and "mil" in units  # mil 文件必须保留单位后缀
        for r in rows:
            if keep_designators is not None and des_col is not None and des_col < len(r):
                des_val = r[des_col].strip('"')
                if des_val and des_val.upper() not in keep_designators:
                    dropped.append(des_val)
                    continue
            nr = list(r)
            for i in coord_cols:
                if i < len(nr):
                    v, u = parse_coord(nr[i])
                    if v is None:
                        continue  # 解析不了就原样保留，交给 check 报阻断
                    if keep:
                        nr[i] = nr[i].strip() if u else f"{nr[i].strip()}mil"
                    elif u in (None, "mm"):
                        nr[i] = _strip_unit(nr[i], u)  # 只剥 mm；其余单位原样保留，避免把 in/mil 数值当 mm
                    # 其他单位（in/inch、混合 mil）原样保留 → check 会报 CPL.UNIT.CONSIST
            out.append(nr)
    else:
        header = list(t["header"])
        out = [list(r) for r in rows]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(out)
    with Path(dst).open("w", encoding="utf-8", newline="") as output_file:
        output_file.write(buf.getvalue())
    res = {"from": t["encoding"] + "/" + t["delimiter"], "to": "utf-8/COMMA", "rows": len(out),
           "blank_lines_removed": t["blank_lines_removed"]}
    if keep_designators is not None and kind == "cpl":
        res["dropped_not_in_bom"] = sorted(dropped)
    return res


# ───────────────────────── CLI ─────────────────────────
def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="嘉立创 BOM/坐标 文件复核与规范化")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--bom")
    c.add_argument("--cpl")
    c.add_argument("--board-size", help="板尺寸 WxH(mm)，如 60x40")
    c.add_argument("--gerber", help="Gerber zip，自动取板框尺寸")
    c.add_argument("--json", action="store_true")
    c.add_argument("--json-out", help="将 JSON 结果写入指定文件（默认不覆盖已有文件）")
    c.add_argument("--overwrite", action="store_true", help="允许覆盖已存在的 --json-out 文件")
    n = sub.add_parser("normalize")
    n.add_argument("--bom")
    n.add_argument("--cpl")
    n.add_argument("--out-dir", required=True)
    n.add_argument("--filter-cpl-by-bom", action="store_true",
                   help="同时传 --bom 与 --cpl 时，剔除 CPL 中不在 BOM 内的位号（如 EDA 自动排出 BOM 的 NC/DNP 裸焊盘）")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "normalize":
            if not (a.bom or a.cpl):
                ap.error("normalize 至少提供 --bom 或 --cpl")
            if a.filter_cpl_by_bom and not (a.bom and a.cpl):
                ap.error("--filter-cpl-by-bom 需要同时提供 --bom 与 --cpl")
            od = Path(a.out_dir)
            if not od.is_dir():
                print(f"BLOCKED: 目录不存在 {od}", file=sys.stderr)
                return 2
            bom_keys = _bom_designator_keys(a.bom) if a.filter_cpl_by_bom else None
            for kind, src in (("bom", a.bom), ("cpl", a.cpl)):
                if not src:
                    continue
                dst = od / f"{Path(src).stem}.normalized.csv"
                if dst.exists():
                    print(f"BLOCKED: {dst} 已存在，拒绝覆盖", file=sys.stderr)
                    return 2
                print(f"{kind.upper()} → {dst}  {normalize(src, dst, kind, keep_designators=bom_keys if kind == 'cpl' else None)}")
            return 0
        if not (a.bom or a.cpl):
            ap.error("至少提供 --bom 或 --cpl")
        board = None
        if a.board_size:
            m = re.fullmatch(r"(\d+(?:\.\d+)?)[xX](\d+(?:\.\d+)?)", a.board_size)
            if not m:
                ap.error("--board-size 形如 60x40")
            board = (float(m.group(1)), float(m.group(2)))
        elif a.gerber:
            board = board_from_gerber(a.gerber)
        items, info = run_checks(a.bom, a.cpl, board)
    except (Unsupported, OSError) as e:
        print(f"BLOCKED: {e}", file=sys.stderr)
        return 2
    blocks = sum(1 for i in items if i["status"] == "BLOCK")
    payload = {"info": info, "items": items, "exit": 1 if blocks else 0}
    if a.json_out:
        out_p = Path(a.json_out)
        if out_p.exists() and not a.overwrite:
            print(f"BLOCKED: {out_p} 已存在，拒绝覆盖（加 --overwrite 允许覆盖）", file=sys.stderr)
            return 2
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if a.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1 if blocks else 0
    for k, v in info.items():
        print(f"{k}：{v['file']}｜{v['encoding']}/{v['delimiter']}｜{v['rows']} 行")
    tag = {"BLOCK": "【阻断级】", "WARN": "【中风险】", "PASS": "  PASS  "}
    for i in sorted(items, key=lambda x: {"BLOCK": 0, "WARN": 1, "PASS": 2}[x["status"]]):
        print(f"{tag[i['status']]} {i['id']}：{i['msg']}")
    print("\n结论：" + ("存在阻断项，禁止用于下单上传" if blocks else "声明范围内无阻断（不代表 C 编号与器件对应，也不代表可贴装）"))
    return 1 if blocks else 0


if __name__ == "__main__":
    sys.exit(main())
