#!/usr/bin/env python3
"""缺陷注入 + 单元 + 规范库完整性测试。

核心原则：拿夹具包当基线，故意植入缺陷，每一种缺陷都必须被对应门禁抓到；漏报 = 不合格。
默认离线运行；加 --live 额外测试对运行中 EDA 的 DRC 与导出（走内置 CLI，需有 alive 会话且当前是 PCB；本 skill 不使用任何网关/Bridge 通道）。
退出码：0 全部通过；1 有失败。

环境变量 JLCEDA_REAL_FIXTURES=<目录>（可选）：追加“真实导出文件回归”。目录里按以下名字放你自己的文件即可，缺哪个就跳过哪个：
  real_new_export.zip   real_old_unrouted.zip   real_bom_utf16.csv   real_cpl_utf16.csv   process_2layer_1oz.json
这些文件不随 skill 分发（含真实设计）；它们只在你本机参与回归，断言是“不应误报阻断”这类与具体设计无关的性质。
"""
import contextlib
import io
import json
import os
import re
import shutil
import sys
sys.dont_write_bytecode = True
import tempfile
import zipfile
from pathlib import Path

os.environ["PYTHONDONTWRITEBYTECODE"] = "1"  # prevent test subprocesses from creating caches
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tools"))
import bom_cpl_guard as bg  # noqa: E402
import cli_client as cc  # noqa: E402  # 唯一 EDA 通道，红线/分批保护必须被测到
import gerber_guard as gg  # noqa: E402
import release as rel  # noqa: E402
import rules_check as rc  # noqa: E402
import spec_drift as sd  # noqa: E402
import workflow as wfm  # noqa: E402
import spec_check as sc  # noqa: E402

FIX = HERE / "fixtures"
BASE = FIX / "synthetic_2layer_fs45.zip"
OLD = FIX / "synthetic_2layer_fs26_unrouted.zip"
PROC = FIX / "process_2layer_1oz.json"
NBOM = FIX / "synthetic_native_bom_utf16.csv"
NCPL = FIX / "synthetic_native_cpl_utf16.csv"

RESULTS = []


def load(zp):
    with zipfile.ZipFile(zp) as z:
        return {Path(i.filename).name: z.read(i) for i in z.infolist() if not i.is_dir()}


def dump(files, path):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in files.items():
            z.writestr(n, b)


def run_guard(files, process=PROC, extra=()):
    """返回 (退出码, 输出文本)。"""
    with tempfile.TemporaryDirectory() as td:
        zp = Path(td) / "t.zip"
        dump(files, zp)
        args = [str(zp)]
        if process:
            args += ["--process", str(process)]
        args += list(extra)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = gg.main(args)
        return code, buf.getvalue()


import hashlib as _hl


def hashlib_sha(p):
    return _hl.sha256(Path(p).read_bytes()).hexdigest()


def record(tid, name, ok, detail=""):
    RESULTS.append((tid, name, ok, detail))


def expect(tid, name, code, out, want_code, *want_in, not_in=()):
    miss = [w for w in want_in if w not in out]
    bad = [w for w in not_in if w in out]
    ok = (code == want_code) and not miss and not bad
    detail = ""
    if not ok:
        detail = f"退出码={code}(期望{want_code}) 缺失={miss} 不应出现={bad}"
    record(tid, name, ok, detail)


def sub(b, old, new, count=0):
    t = b.decode("utf-8")
    assert old in t, f"夹具中未找到 {old!r}，测试需要更新"
    return (t.replace(old, new) if count == 0 else t.replace(old, new, count)).encode("utf-8")


def section_aperture(b, section):
    """找到某段落(Track/Text…)之后第一个 G54Dnn 选用的光圈编号。"""
    t = b.decode("utf-8")
    i = t.find(f"G04 {section} Start*")
    assert i >= 0, f"没有 {section} 段"
    return int(re.search(r"G54D(\d+)\*", t[i:]).group(1))


def set_aperture_dia(b, apno, dia):
    t = b.decode("utf-8")
    new, n = re.subn(rf"%ADD{apno}C,[\d.]+\*%", f"%ADD{apno}C,{dia}*%", t)
    assert n == 1, f"光圈 D{apno} 不是圆形或不唯一"
    return new.encode("utf-8")


# ───────────────────────── Gerber 包缺陷注入 ─────────────────────────
def test_gerber():
    base = load(BASE)

    c, o = run_guard(base)
    expect("G00", "合成基线包：无阻断、板框闭合", c, o, 0, "GB.OUTLINE.CLOSED", "60.000", not_in=("【阻断级】",))

    f = dict(base); f.pop("Gerber_BoardOutlineLayer.GKO")
    c, o = run_guard(f); expect("G01", "缺板框文件 GKO", c, o, 1, "GB.FILE.REQUIRED")

    f = dict(base); f["Gerber_TopLayer.GTL"] = sub(f["Gerber_TopLayer.GTL"], "M02*", "")
    c, o = run_guard(f); expect("G02", "铜层被截断(无 M02)", c, o, 1, "GB.END.M02")

    f = dict(base)
    t = f["Gerber_BoardOutlineLayer.GKO"].decode()
    lines = t.splitlines()
    idx = max(i for i, l in enumerate(lines) if "D01*" in l)
    del lines[idx]
    f["Gerber_BoardOutlineLayer.GKO"] = "\n".join(lines).encode()
    c, o = run_guard(f); expect("G03", "板框缺一条边(不闭合)", c, o, 1, "GB.OUTLINE.CLOSED", "未闭合")

    f = dict(base); f["Gerber_BottomSolderMaskLayer.GBS"] = b""
    c, o = run_guard(f); expect("G04", "0 字节空文件", c, o, 1, "GB.FILE.EMPTY")

    f = dict(base); f["Gerber_TopSolderMaskLayer.GTS"] = sub(f["Gerber_TopSolderMaskLayer.GTS"], "%MOMM*%", "%MOIN*%")
    c, o = run_guard(f); expect("G05", "单位不一致(mm/in 混用)", c, o, 1, "GB.UNIT.CONSIST")

    f = dict(base)
    ap = section_aperture(f["Gerber_TopLayer.GTL"], "Track")
    f["Gerber_TopLayer.GTL"] = set_aperture_dia(f["Gerber_TopLayer.GTL"], ap, 0.05)
    c, o = run_guard(f); expect("G06", "植入 0.05mm 细走线", c, o, 1, "PCB.TRACE.WIDTH_MIN", "【阻断级】")

    f = dict(base)
    for n in ("Drill_PTH_Through.DRL", "Drill_PTH_Through_Via.DRL"):
        f[n] = sub(f[n], "T01C0.30505", "T01C0.10000")
    c, o = run_guard(f); expect("G07", "植入 0.1mm 过孔(双层板极限 0.15)", c, o, 1, "PCB.DRILL.PLATED_MIN", "【阻断级】")

    c, o = run_guard(base, process=_tmp_process({"layers": 4, "copper_oz": 1, "thickness_mm": 1.6, "surface": "ENIG"}))
    expect("G08", "声明 4 层但包是 2 层", c, o, 1, "GB.LAYERS.MATCH")

    f = dict(base); f["Gerber_InnerLayer1.G1"] = base["Gerber_TopLayer.GTL"]
    c, o = run_guard(f); expect("G09", "声明 2 层但包里有内层文件", c, o, 1, "GB.LAYERS.MATCH")

    f = dict(base)
    head = "\n".join(l for l in f["Gerber_BottomLayer.GBL"].decode().splitlines() if l.startswith(("G04", "%")))
    f["Gerber_BottomLayer.GBL"] = (head + "\nM02*\n").encode()
    c, o = run_guard(f); expect("G10", "底层铜被清空(几乎为空)", c, o, 0, "GB.COPPER.EMPTY", "【中风险】")

    f = dict(base); f["Drill_PTH_Through_Via.DRL"] = sub(f["Drill_PTH_Through_Via.DRL"], "T01C0.30505", "T01C0.35000")
    c, o = run_guard(f); expect("G11", "Via 钻孔与 PTH 钻孔不一致", c, o, 1, "GB.DRILL.VIA_SUBSET")

    f = dict(base)
    ap = section_aperture(f["Gerber_TopSilkscreenLayer.GTO"], "Text")
    f["Gerber_TopSilkscreenLayer.GTO"] = set_aperture_dia(f["Gerber_TopSilkscreenLayer.GTO"], ap, 0.05)
    c, o = run_guard(f); expect("G12", "丝印文字线粗 0.05mm", c, o, 1, "PCB.SILK.WIDTH_MIN", "【阻断级】")

    f = dict(base)
    # 不依赖具体格式(旧版 2:6 / 新版 4:5)：把"前导零省略 L"改成"尾随零省略 T"
    f["Gerber_TopLayer.GTL"] = re.sub(r"%FSLA", "%FSTA", f["Gerber_TopLayer.GTL"].decode(), count=1).encode()
    c, o = run_guard(f); expect("G13", "不支持的坐标格式(FST)不得当作通过", c, o, 1, "GB.PARSE", "BLOCKED")

    c, o = run_guard(base, process=None)
    expect("G14", "不给工艺声明 → BLOCKED，不猜工艺", c, o, 2, "未提供 --process")

    c, o = run_guard(base, process=_tmp_process({"layers": 2}))
    expect("G14b", "工艺声明缺铜厚 → BLOCKED(不猜 1oz)，且不崩溃", c, o, 2, "copper_oz")

    c, o = run_guard(base, process=None, extra=["--structure-only"])
    expect("G15", "显式 --structure-only 允许跳过规范复核", c, o, 0, "未做规范复核")

    f = dict(base); f.pop("Drill_PTH_Through.DRL"); f.pop("Drill_PTH_Through_Via.DRL")
    c, o = run_guard(f); expect("G16", "缺钻孔文件(应告警)", c, o, 0, "GB.FILE.EXPECTED", "Drill_PTH_Through.DRL")

    f = dict(base); f["Drill_NPTH_Through.DRL"] = sub(f["Drill_NPTH_Through.DRL"], "M30", "")
    c, o = run_guard(f); expect("G17", "钻孔文件被截断(无 M30)", c, o, 1, "GB.END.M30")

    c, o = run_guard(base, extra=["--strict"])
    expect("G18", "严格模式：未覆盖项 → BLOCKED", c, o, 2, "待证据")

    c, o = run_guard(base)
    expect("G19", "基线：NPTH 0.25mm 触发防堵孔提醒(WARN)", c, o, 0, "PCB.NPTH.DRILL_REC", "【中风险】")

    c, o = run_guard(load(OLD))
    expect("G20", "旧版未布线真实包：告警走线缺失/底层近空，不误报阻断", c, o, 0, "GB.TRACK.NONE", "GB.COPPER.EMPTY", not_in=("【阻断级】",))

    # 丝印文字与图形必须分开：把"非文字图形"细线植入后，不应触发字符线粗阻断
    f = dict(base)
    gto = f["Gerber_TopSilkscreenLayer.GTO"].decode()
    m = re.search(r"%ADD(\d+)C,0\.0762\*%", gto)  # 元件轮廓(PolygonModel 段)用的细线光圈
    assert m, "夹具中没有 0.0762 的轮廓光圈，测试需要更新"
    f["Gerber_TopSilkscreenLayer.GTO"] = set_aperture_dia(f["Gerber_TopSilkscreenLayer.GTO"], int(m.group(1)), 0.03)
    c, o = run_guard(f)
    expect("G21", "仅元件轮廓图形变细：不属于'字符粗细'，不得误判阻断", c, o, 0, "非文字图形", not_in=("【阻断级】 PCB.SILK",))


_TMP = []


def _tmp_process(d):
    td = tempfile.mkdtemp()
    p = Path(td) / "p.json"
    p.write_text(json.dumps(d), encoding="utf-8")
    _TMP.append(p)
    return p



# ───────────────────────── BOM / 坐标 缺陷注入 ─────────────────────────
def _norm_texts():
    """把真实原生文件规范化，返回 (bom_text, cpl_text)。"""
    with tempfile.TemporaryDirectory() as td:
        outs = []
        for src, kind in ((NBOM, "bom"), (NCPL, "cpl")):
            dst = Path(td) / f"{kind}.csv"
            bg.normalize(src, dst, kind)
            outs.append(dst.read_text(encoding="utf-8"))
    return outs[0], outs[1]


def run_bc(bom=None, cpl=None, extra=(), suffix=".csv"):
    with tempfile.TemporaryDirectory() as td:
        args = ["check"]
        for k, txt in (("--bom", bom), ("--cpl", cpl)):
            if txt is not None:
                f = Path(td) / (k[2:] + suffix)
                with f.open("w", encoding="utf-8", newline="") as output_file:
                    output_file.write(txt)
                args += [k, str(f)]
        args += list(extra)
        buf, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            code = bg.main(args)
        return code, buf.getvalue() + err.getvalue()


def _rewrite(txt, fn):
    """用 csv 解析后对 (header, rows) 做变换再写回，避免手工拼接出错。"""
    import csv as _csv
    rows = list(_csv.reader(io.StringIO(txt)))
    rows = fn(rows)
    o = io.StringIO()
    _csv.writer(o, lineterminator="\n").writerows(rows)
    return o.getvalue()


def test_bomcpl():
    bom, cpl = _norm_texts()
    BOARD = ["--board-size", "60x40"]
    c, o = run_bc(bom, cpl, BOARD)
    expect("K00", "基线(规范化后的原生形态BOM+CPL)：无阻断、位号集合一致", c, o, 0, "X.BOM_CPL.SET", "20 个", not_in=("【阻断级】",))

    # 原生(UTF-16 + 制表符 + mm 后缀)直接检查：不阻断，但提示转换
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = bg.main(["check", "--bom", str(NBOM), "--cpl", str(NCPL), *BOARD])
    expect("K01", "真实原生文件：不阻断，提示先规范化", code, buf.getvalue(), 0, "FILE.ENC.NATIVE", "utf-16")

    def drop_col(name):
        def f(rows):
            i = [h.lower() for h in rows[0]].index(name.lower())
            return [[c for j, c in enumerate(r) if j != i] for r in rows]
        return f

    c, o = run_bc(_rewrite(bom, drop_col("Footprint")), None); expect("K02", "BOM 缺 Footprint 列", c, o, 1, "BOM.COL.REQUIRED")
    c, o = run_bc(None, _rewrite(cpl, drop_col("Rotation"))); expect("K03", "CPL 缺 Rotation 列", c, o, 1, "CPL.COL.REQUIRED")

    def set_cell(rowi, col, val):
        def f(rows):
            ci = [h.lower() for h in rows[0]].index(col.lower())
            rows[rowi][ci] = val
            return rows
        return f

    # rows[0]=表头；rows[1]=BUZZER1；rows[2]=C1,C2,C3；rows[3]=C4..C8
    c, o = run_bc(_rewrite(bom, set_cell(2, "Designator", "C1，C2，C3")), None)
    expect("K04", "中文逗号分隔位号", c, o, 1, "BOM.DES.SEP")
    c, o = run_bc(_rewrite(bom, set_cell(2, "Designator", "C1,c1,C3")), None)
    expect("K05", "C1 与 c1 大小写冲突", c, o, 1, "BOM.DES.CASE_DUP")
    c, o = run_bc(_rewrite(bom, set_cell(2, "Quantity", "2")), None)
    expect("K06", "Quantity 与位号数不一致", c, o, 1, "BOM.QTY.MATCH")
    c, o = run_bc(_rewrite(bom, set_cell(2, "Designator", "C#1,C2,C3")), None)
    expect("K07", "位号含 # 禁用字符", c, o, 1, "BOM.DES.CHARS")
    c, o = run_bc(_rewrite(bom, set_cell(2, "Designator", "电容1,C2,C3")), None)
    expect("K08", "中文位号", c, o, 1, "BOM.DES.CHARS")
    c, o = run_bc(_rewrite(bom, set_cell(2, "Designator", "C" + "1" * 70 + ",C2,C3")), None)
    expect("K09", "位号超过 64 字符", c, o, 1, "BOM.DES.LEN")
    c, o = run_bc(_rewrite(bom, set_cell(2, "Designator", "C3-1")), None)
    expect("K10", "范围起始大于结束 (C3-1)", c, o, 1, "BOM.DES.RANGE")
    c, o = run_bc(_rewrite(bom, lambda r: set_cell(2, "Designator", "C1-3")(set_cell(2, "Quantity", "3")(r))), None)
    expect("K11", "合法范围写法 C1-3 展开后数量一致(不得误报)", c, o, 0, not_in=("BOM.DES.RANGE", "BOM.QTY.MATCH", "【阻断级】"))
    c, o = run_bc(_rewrite(bom, set_cell(2, "Comment", "")), None)
    expect("K12", "Comment 为空", c, o, 1, "BOM.EMPTY.FIELD")
    c, o = run_bc(_rewrite(bom, lambda r: r + [["", "", "合计", "", ""] + [""] * (len(r[0]) - 5)]), None)
    expect("K13", "BOM 含合计行(应告警，且不被当器件)", c, o, 0, "BOM.TOTAL_ROW", not_in=("【阻断级】",))
    c, o = run_bc(_rewrite(bom, set_cell(2, "Supplier Part", "X123")), None)
    expect("K14", "C 编号格式错误(告警)", c, o, 0, "BOM.LCSC.FORMAT", "X123")
    c, o = run_bc(_rewrite(bom, set_cell(2, "Supplier Part", "")), None)
    expect("K15", "缺 C 编号(告警)", c, o, 0, "BOM.LCSC.MISSING")
    c, o = run_bc(_rewrite(bom, set_cell(2, "Comment", "100")), None)
    expect("K16", "Comment 只有数字 100 有歧义(告警)", c, o, 0, "BOM.COMMENT.AMBIG")

    # ── 坐标 ──
    c, o = run_bc(None, _rewrite(cpl, lambda r: [[h + "(mm)" if h in ("Mid X", "Mid Y") else h for h in r[0]]] + r[1:]))
    expect("K17", "CPL 表头带单位 Mid X(mm)", c, o, 1, "CPL.HEADER.UNIT")
    c, o = run_bc(None, _rewrite(cpl, set_cell(1, "Layer", "Middle"))); expect("K18", "Layer 非 T/B", c, o, 1, "CPL.LAYER")
    c, o = run_bc(None, _rewrite(cpl, set_cell(1, "Rotation", "86.4571"))); expect("K19", "旋转角 4 位小数", c, o, 1, "CPL.ROT.NUMERIC")
    c, o = run_bc(None, _rewrite(cpl, set_cell(1, "Rotation", "九十"))); expect("K20", "旋转角非数字", c, o, 1, "CPL.ROT.NUMERIC")
    c, o = run_bc(None, _rewrite(cpl, set_cell(1, "Mid X", "500")), BOARD)
    expect("K21", "器件坐标超出板尺寸(极差>板)", c, o, 1, "CPL.RANGE.BOARD")
    c, o = run_bc(None, _rewrite(cpl, set_cell(1, "Mid X", "abc"))); expect("K22", "坐标不是数字", c, o, 1, "CPL.UNIT.CONSIST")
    c, o = run_bc(None, _rewrite(cpl, lambda r: set_cell(1, "Mid X", "10mil")(r)))
    expect("K23", "mm 与 mil 混用", c, o, 1, "CPL.UNIT.CONSIST", "混用")
    c, o = run_bc(None, _rewrite(cpl, lambda r: r + [r[1]])); expect("K24", "CPL 位号重复", c, o, 1, "CPL.DES.DUP")
    c, o = run_bc(None, cpl, ["--board-size", "50x30"]); expect("K25", "板尺寸给小了 → 极差超板", c, o, 1, "CPL.RANGE.BOARD")
    c, o = run_bc(None, cpl); expect("K26", "未给板尺寸 → 告警未检查极差(不静默通过)", c, o, 0, "未提供板尺寸")

    # ── 交叉 ──
    c, o = run_bc(_rewrite(bom, lambda r: r + [["99", "1", "X", "U99", "SOT-23"] + [""] * (len(r[0]) - 5)]), cpl, BOARD)
    expect("K27", "BOM 多出 U99，坐标里没有", c, o, 1, "X.BOM_CPL.SET", "U99")
    c, o = run_bc(bom, _rewrite(cpl, lambda r: r[:-1]), BOARD)
    expect("K28", "坐标缺一个位号", c, o, 1, "X.BOM_CPL.SET")

    # ── 格式 ──
    with tempfile.TemporaryDirectory() as td:
        x = Path(td) / "a.xlsx"; x.write_bytes(b"PK\x03\x04")
        buf, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            code = bg.main(["check", "--bom", str(x)])
        record("K29", "xlsx 不解析 → BLOCKED(2)，不当作通过", code == 2 and "xls" in err.getvalue())
    with tempfile.TemporaryDirectory() as td:
        dst = Path(td) / "o.csv"; info = bg.normalize(NCPL, dst, "cpl")
        t = dst.read_text(encoding="utf-8")
        ok = "mm" not in t.split("\n")[1] and "\t" not in t and t.startswith("Designator,") and info["to"] == "utf-8/COMMA"
        record("K30", "normalize：UTF-8+逗号、坐标去 mm 后缀、无制表符", ok)
        buf, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            code = bg.main(["normalize", "--cpl", str(NCPL), "--out-dir", td])
        code2 = None
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code2 = bg.main(["normalize", "--cpl", str(NCPL), "--out-dir", td])
        record("K31", "normalize 拒绝覆盖已存在文件", code == 0 and code2 == 2)
    # mil 文件规范化后必须保留单位后缀
    mil = "Designator,Mid X,Mid Y,Layer,Rotation\nR1,1000mil,2000mil,T,0\nR2,1500mil,2000mil,T,90\n"
    with tempfile.TemporaryDirectory() as td:
        a = Path(td) / "m.csv"; a.write_text(mil, encoding="utf-8"); b = Path(td) / "m.out.csv"
        bg.normalize(a, b, "cpl")
        record("K32", "mil 文件规范化后保留 mil 后缀(官方要求)", "mil" in b.read_text(encoding="utf-8"))

    # 位号完全重复（非大小写冲突）：两行 Designator 一字不差
    def _dup_des(rows):
        ci = [h.lower() for h in rows[0]].index("designator")
        rows[3][ci] = rows[2][ci]
        return rows
    c, o = run_bc(_rewrite(bom, _dup_des), None)
    expect("K38", "位号完全重复(两行 Designator 相同) → BOM.DES.DUP BLOCK", c, o, 1, "BOM.DES.DUP")

    # mil 单位但某行坐标缺后缀：官方要求 mil 数值必须注明单位
    def _mil_no_suffix(rows):
        ci_x = [h.lower() for h in rows[0]].index("mid x")
        ci_y = [h.lower() for h in rows[0]].index("mid y")
        for r in rows[1:]:
            for ci in (ci_x, ci_y):
                if ci < len(r) and r[ci] and not r[ci].endswith(("mm", "mil")):
                    r[ci] = r[ci] + "mil"
        if ci_x < len(rows[1]):
            rows[1][ci_x] = rows[1][ci_x][:-3]  # 只这一行去掉 mil
        return rows
    c, o = run_bc(None, _rewrite(cpl, _mil_no_suffix))
    expect("K39", "mil 单位但某行坐标无后缀 → CPL.UNIT.MIL_SUFFIX BLOCK", c, o, 1, "CPL.UNIT.MIL_SUFFIX")

# ───────────────────────── spec_check 单元 ─────────────────────────
def ev(process, meas, smt=False, partial=True):
    sets = [(sc.load_json(sc.DATA / "jlc-pcb-capabilities.json"), "pcb")]
    if smt:
        sets.append((sc.load_json(sc.DATA / "jlc-smt-capabilities.json"), "smt"))
    res, summ, code = sc.evaluate(process, meas, sets, partial=partial)
    return {r["rule_id"]: r for r in res}, summ, code


P2 = {"layers": 2, "copper_oz": 1, "thickness_mm": 1.6, "surface": "ENIG", "edge": "routed", "mask_color": "green"}


def test_spec():
    st = lambda rid, process, meas, **k: ev(process, meas, **k)[0][rid]["status"]  # noqa: E731

    record("S01", "线宽 0.098 < 极限 → BLOCK", st("PCB.TRACE.WIDTH_MIN", P2, {"min_track_width": 0.098}) == "BLOCK")
    record("S02", "线宽 0.10(常用值) → WARN 不是 BLOCK", st("PCB.TRACE.WIDTH_MIN", P2, {"min_track_width": 0.10}) == "WARN")
    record("S03", "线宽 0.127(达到建议) → PASS", st("PCB.TRACE.WIDTH_MIN", P2, {"min_track_width": 0.127}) == "PASS")
    P4 = {**P2, "layers": 4}
    record("S04", "多层 1oz 3.5mil(0.0889) → 不 BLOCK", st("PCB.TRACE.WIDTH_MIN", P4, {"min_track_width": 0.0889}) == "WARN")
    record("S05", "多层 1oz 0.08 → BLOCK", st("PCB.TRACE.WIDTH_MIN", P4, {"min_track_width": 0.08}) == "BLOCK")
    P1 = {**P2, "layers": 1}
    record("S06", "单层 0.2mm 孔 < 单层极限 0.3 → BLOCK", st("PCB.DRILL.PLATED_MIN", P1, {"min_plated_drill": 0.2}) == "BLOCK")
    record("S07", "双层 0.2mm 孔 → 不 BLOCK(层别正确选取)", st("PCB.DRILL.PLATED_MIN", P2, {"min_plated_drill": 0.2}) != "BLOCK")
    r = ev(P2, {"min_plated_drill": 0.15})[0]["PCB.DRILL.PLATED_MIN"]
    record("S08", "0.15mm 孔 → 命中官方'非常规费用高'标记", any("COST_TRIGGER" in f for f in r["flags"]))
    record("S09", "板厚 1.5 不在常规集合 → BLOCK", st("PCB.BOARD.THICKNESS", {**P2, "thickness_mm": 1.5}, {}) == "BLOCK")
    record("S10", "板厚 1.6 → PASS", st("PCB.BOARD.THICKNESS", P2, {}) == "PASS")
    P6 = {**P2, "layers": 6, "surface": "HASL_LEADFREE"}
    record("S11", "6 层 + 喷锡 → BLOCK", st("PCB.FINISH.HASL_NOT_FOR_6L", P6, {}) == "BLOCK")
    record("S12", "6 层 + 沉金 → PASS", st("PCB.FINISH.HASL_NOT_FOR_6L", {**P6, "surface": "ENIG"}, {}) == "PASS")
    record("S13", "V割距边 0.3 < 0.4 → BLOCK", st("PCB.EDGE.VCUT", {**P2, "edge": "vcut"}, {"min_copper_to_edge": 0.3}) == "BLOCK")
    rs = ev({**P2, "edge": "routed"}, {"min_copper_to_edge": 0.3})[0]
    record("S14", "锣边 0.3 ≥ 0.2 → PASS，且不触发V割规则", rs["PCB.EDGE.ROUTED"]["status"] == "PASS" and "PCB.EDGE.VCUT" not in rs)
    record("S15", "黑色阻焊桥 0.11 < 0.13 → WARN", st("PCB.MASK.BRIDGE_1OZ_DARK", {**P2, "mask_color": "black"}, {"min_mask_bridge": 0.11}) == "WARN")
    record("S16", "绿色阻焊桥 0.11 ≥ 0.10 → PASS", st("PCB.MASK.BRIDGE_1OZ_COLOR", P2, {"min_mask_bridge": 0.11}) == "PASS")
    _, _, c1 = ev(P2, {"min_track_width": 0.2}, partial=False)
    _, _, c2 = ev(P2, {"min_track_width": 0.2}, partial=True)
    record("S17", "严格模式缺证据→2；局部模式→0", c1 == 2 and c2 == 0)
    rr, _, _ = ev({**P2}, {})
    record("S18", "不声明 smt 时 SMT 规则不参与", not any(k.startswith("SMT.") for k in rr))
    rr, _, _ = ev({**P2, "smt": "standard"}, {"mark_count": 2}, smt=True)
    record("S19", "标准型 SMT：Mark 点只有 2 个 → BLOCK", rr["SMT.MARK.COUNT"]["status"] == "BLOCK")
    record("S20", "规范库自检通过(来源/原文片段齐全)", not (sc.validate_data(sc.load_json(sc.DATA / "jlc-pcb-capabilities.json"), "pcb")
                                                          + sc.validate_data(sc.load_json(sc.DATA / "jlc-smt-capabilities.json"), "smt")))
    bad = {"sources": {"X": {"tier": "T3", "url": "u", "fetched_at": "d"}},
           "rules": [{"id": "A", "name": "n", "key": "k", "op": ">=", "limit": {"value": 1, "src": "X", "quote": ""}},
                     {"id": "B", "name": "n", "key": "k", "op": ">=", "limit": {"value": 1, "src": "NOPE", "quote": "q"}}]}
    pr = " ".join(sc.validate_data(bad))
    record("S21", "规范库自检能拒绝：T3 来源 / 空原文片段 / 未登记来源", "T3" in pr and "quote" in pr and "未在 sources" in pr)
    for tid, proc, name in (
        ("S22", {"copper_oz": 1}, "process 缺 layers → 拒绝(不猜工艺)"),
        ("S23", {"layers": 2}, "process 缺 copper_oz → 拒绝(不再默认 1oz)"),
        ("S24", {"layers": 2, "copper_oz": None}, "copper_oz=null(模板未填) → 拒绝"),
    ):
        try:
            sc.evaluate(proc, {}, [(sc.load_json(sc.DATA / "jlc-pcb-capabilities.json"), "pcb")])
            record(tid, name, False)
        except ValueError:
            record(tid, name, True)



# ───────────────────────── 规则门禁(设计规则配置 vs 工艺) ─────────────────────────
def _rc(cfg, process):
    res, summ, meas, notes, code = rc.run(cfg, process)
    return {r["rule_id"]: r["status"] for r in res}, code, meas, notes, summ


def test_rules_check():
    import copy
    presets = json.loads((ROOT / "data" / "rule-presets" / "_all_raw.json").read_text(encoding="utf-8"))
    P_DBL = {"layers": 2, "copper_oz": 1, "thickness_mm": 1.6, "surface": "ENIG", "edge": "routed", "mask_color": "green"}
    two = presets["JLCPCB Capability(Two Layers Board)"]
    st, code, meas, notes, summ = _rc(two, P_DBL)
    record("R01", "官方双层预设对照双层 1oz：全部 PASS、无阻断", code == 0 and set(st.values()) == {"PASS"}, str(st))
    record("R02", "汇总口径自洽：已评估数 == 适用数", summ["evaluated"] == summ["total_applicable"], str(summ))
    for nm, lay in (("JLCPCB Capability(Single Layer Board)", 1), ("JLCPCB Capability(Multiple Layers Board)", 4)):
        s2, c2, *_ = _rc(presets[nm], {**P_DBL, "layers": lay})
        record(f"R03-{lay}", f"官方预设 {nm[-20:-1]} 对照其层别：无阻断", c2 == 0, str(s2))

    def mut(path, val):
        c = copy.deepcopy(two)
        o = c
        for k in path[:-1]:
            o = o[k]
        o[path[-1]] = val
        return c

    tr = ["Physics", "Track", "copperThickness1oz", "form", "strokeWidthMin"]
    st, code, *_ = _rc(mut(tr, 0.05), P_DBL)
    record("R04", "规则线宽下限 0.05mm 低于工艺极限 → BLOCK", code == 1 and st["PCB.TRACE.WIDTH_MIN"] == "BLOCK")
    st, code, *_ = _rc(mut(tr, 0.11), P_DBL)
    record("R05", "规则线宽下限 0.11mm(介于极限与建议) → WARN 不阻断", code == 0 and st["PCB.TRACE.WIDTH_MIN"] == "WARN")
    c = copy.deepcopy(two); c["Spacing"]["Safe Spacing"]["copperThickness1oz"]["table"][0][0] = 0.05
    st, code, *_ = _rc(c, P_DBL)
    record("R06", "规则线-线间距 0.05mm → BLOCK", code == 1 and st["PCB.TRACE.SPACE_MIN"] == "BLOCK")
    c = copy.deepcopy(two); c["Spacing"]["Safe Spacing"]["copperThickness1oz"]["table"][1][0] = 0.05
    st, code, *_ = _rc(c, P_DBL)
    record("R07", "规则焊盘-走线间距 0.05mm → BLOCK", code == 1 and st["PCB.PAD.TO_TRACK"] == "BLOCK")
    c = copy.deepcopy(two); c["Spacing"]["Safe Spacing"]["copperThickness1oz"]["table"][11][0] = 0.1
    st, code, *_ = _rc(c, P_DBL)
    record("R08", "规则走线-板框间距 0.1mm 低于锣边 0.2 → BLOCK", code == 1 and st["PCB.EDGE.ROUTED"] == "BLOCK")
    st, code, *_ = _rc(mut(["Physics", "Via Size", "viaSize", "form", "viaInnerdiameterMin"], 0.1), P_DBL)
    record("R09", "规则最小过孔内径 0.1mm 低于双层极限 0.15 → BLOCK", code == 1 and st["PCB.DRILL.PLATED_MIN"] == "BLOCK")
    st, code, *_ = _rc(mut(["Physics", "Via Size", "viaSize", "form", "viaOuterdiameterMin"], 0.2), P_DBL)
    record("R10", "规则最小过孔外径 0.2mm 低于极限 0.25 → BLOCK", code == 1 and st["PCB.VIA.OUTER_MIN"] == "BLOCK")
    st, code, *_ = _rc(mut(["Spacing", "Other Spacing", "otherClearance", "form", "hole2Hole"], 0.1), P_DBL)
    record("R11", "规则孔到孔 0.1mm 低于 0.2 → BLOCK", code == 1 and st["PCB.VIA.HOLE_EDGE_GAP"] == "BLOCK")
    c = copy.deepcopy(two); f = c["Expansion"]["Solder Mask Expansion"]["solderMaskExpansion"]["form"]
    f["padToplayerExpansion"] = -0.01
    st, code, *_ = _rc(c, P_DBL)
    record("R12", "规则阻焊单边扩展为负 → BLOCK", code == 1 and st["PCB.MASK.EXPANSION_MIN"] == "BLOCK")
    c = copy.deepcopy(two); del c["Physics"]["Track"]["copperThickness1oz"]
    st, code, meas, notes, _ = _rc(c, P_DBL)
    record("R13", "规则里缺 1oz 线宽段 → 不猜：不出线宽结论并给出说明", "PCB.TRACE.WIDTH_MIN" not in st and any("线宽" in n for n in notes))
    st, code, meas, notes, _ = _rc(two, {**P_DBL, "copper_oz": 2})
    record("R14", "2oz 取 2oz 段规则：线宽下限 0.203 达到 2oz 建议值", code == 0 and st["PCB.TRACE.WIDTH_MIN"] == "PASS", str(st))
    buf, err = io.StringIO(), io.StringIO()
    with tempfile.TemporaryDirectory() as td:
        pf = Path(td) / "p.json"; pf.write_text(json.dumps({"layers": 2, "copper_oz": None}), encoding="utf-8")
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            code = rc.main(["--preset", "JLCPCB Capability(Two Layers Board)", "--process", str(pf)])
    record("R15", "copper_oz 未声明 → BLOCKED(2)，不猜工艺", code == 2 and "copper_oz" in err.getvalue())
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
        code = rc.main(["--preset", "不存在的预设", "--process", str(PROC)])
    record("R16", "预设名不存在 → BLOCKED(2) 并列出可选项", code == 2)
    # 两种输入形态：{name,config} 与直接 config
    with tempfile.TemporaryDirectory() as td:
        f1, f2 = Path(td) / "a.json", Path(td) / "b.json"
        f1.write_text(json.dumps({"name": "x", "config": two}), encoding="utf-8")
        f2.write_text(json.dumps(two), encoding="utf-8")
        ok = True
        for f in (f1, f2):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                ok = ok and rc.main(["--config", str(f), "--process", str(PROC)]) == 0
    record("R17", "--config 同时支持 {name,config} 与裸 config 两种形态", ok)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cdump = rc.main(["--dump-js"])
    record("R19", "--dump-js 不需要工艺声明，输出可交给 bridge 执行的单句 JS", cdump == 0 and "getCurrentRuleConfiguration" in buf.getvalue())
    # N/A：板上没有某类对象
    rr, _, _ = ev(P2, {"min_th_annular": sc.NONE_PRESENT, "min_track_width": 0.2})
    record("R18", "实测值 NONE_PRESENT → N/A(板上无此类对象)，不当缺证据", rr["PCB.TH.ANNULAR_MIN"]["status"] == "N/A")


# ───────────────────────── workflow / release / drift ─────────────────────────
def _cap(fn, args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = fn(args)
    return code, out.getvalue() + err.getvalue()


def _proj(td, process=None, gerber=BASE):
    """建一个工程目录：workflow + process + 基线 Gerber + 规范化 BOM/CPL。"""
    d = Path(td) / "proj"; d.mkdir()
    _cap(wfm.main, ["init", str(d), "--name", "demo", "--apply"])
    (d / "process.json").write_text(json.dumps(process or {"layers": 2, "copper_oz": 1, "thickness_mm": 1.6,
                                                         "surface": "ENIG", "edge": "routed", "mask_color": "green"}), encoding="utf-8")
    import shutil as _sh
    _sh.copy2(gerber, d / "gerber.zip")
    bom, cpl = _norm_texts()
    for filename, text in (("bom.csv", bom), ("cpl.csv", cpl)):
        with (d / filename).open("w", encoding="utf-8", newline="") as output_file:
            output_file.write(text)
    return d


def _confirm_all(d, bind, upto=5):
    for i, (g, _n) in enumerate(wfm.GATES[:upto]):
        c, o = _cap(wfm.main, ["confirm", str(d), "--gate", g, "--choice", "1", "--user-reply", f"{i + 1} 通过", *sum([["--bind", b] for b in bind], [])])
        if c != 0:
            return c, o
    return 0, ""


def test_workflow_release_drift():
    with tempfile.TemporaryDirectory() as td:
        d = Path(td) / "p"; d.mkdir()
        c, o = _cap(wfm.main, ["init", str(d)])
        record("W01", "init 默认只预览，不写文件", c == 0 and not (d / "workflow.json").exists())
        c, o = _cap(wfm.main, ["init", str(d), "--apply"])
        record("W02", "init --apply 创建 workflow.json 与 process.json(模板 null)", c == 0 and (d / "workflow.json").exists()
               and json.loads((d / "process.json").read_text(encoding="utf-8"))["layers"] is None)
        c, o = _cap(wfm.main, ["init", str(d), "--apply"])
        record("W03", "init 拒绝覆盖已有 workflow.json", c == 2)
        c, o = _cap(wfm.main, ["status", str(d)])
        record("W04", "未填工艺声明 → status 明确提示缺 layers/copper_oz", c == 0 and "layers" in o and "copper_oz" in o)
    with tempfile.TemporaryDirectory() as td:
        d = _proj(td)
        c, o = _cap(wfm.main, ["confirm", str(d), "--gate", "G1", "--choice", "1", "--user-reply", "  ", "--bind", "process.json"])
        record("W05", "用户原话为空 → BLOCKED（Agent 不得代答）", c == 2)
        c, o = _cap(wfm.main, ["confirm", str(d), "--gate", "G2", "--choice", "1", "--user-reply", "1", "--bind", "process.json"])
        record("W06", "越序确认 G2(G1 未确认) → BLOCKED", c == 2 and "前序" in o)
        c, o = _cap(wfm.main, ["confirm", str(d), "--gate", "G1", "--choice", "1", "--user-reply", "1"])
        record("W07", "通过(1)但不绑定文件 → BLOCKED", c == 2 and "--bind" in o)
        c, o = _cap(wfm.main, ["confirm", str(d), "--gate", "G1", "--choice", "2", "--user-reply", "2 改一下"])
        _c2, so = _cap(wfm.main, ["status", str(d)])
        record("W08", "选 2(修改后重审)被记录，但 G1 仍是 PENDING", c == 0 and "G1 原理图" in so and "PENDING" in so.split("G1")[1].split("\n")[0])
        c, o = _cap(wfm.main, ["confirm", str(d), "--gate", "G9", "--choice", "1", "--user-reply", "1", "--bind", "process.json"])
        record("W09", "未知门禁 → BLOCKED", c == 2)
        c, o = _cap(wfm.main, ["confirm", str(d), "--gate", "G1", "--choice", "1", "--user-reply", "1", "--bind", "nope.txt"])
        record("W10", "绑定的文件不存在 → BLOCKED", c == 2)
        _confirm_all(d, ["process.json"], upto=3)
        (d / "process.json").write_text(json.dumps({"layers": 4, "copper_oz": 1}), encoding="utf-8")
        _c, so = _cap(wfm.main, ["status", str(d)])
        lines = {l.split()[0]: l for l in so.splitlines() if l.strip().startswith("G")}
        record("W11", "被绑定文件变化 → G1 STALE，后续 G2/G3 连带 STALE", all("STALE" in lines[g] for g in ("G1", "G2", "G3")), so)
        c, o = _cap(wfm.main, ["plan", "--task", "rm -rf"]); record("W12", "plan 拒绝非白名单任务", c == 2)
        c, o = _cap(wfm.main, ["run", "--task", "bash"]); record("W13", "run 拒绝非白名单任务(无 shell)", c == 2)
        c, o = _cap(wfm.main, ["plan", "--task", "gerber.guard", "--", "x.zip"]); record("W14", "plan 只打印命令不执行", c == 0 and "gerber_guard.py" in o and "x.zip" in o)
        c, o = _cap(wfm.main, ["run", "--task", "spec.validate"]); record("W15", "run 调用白名单脚本并传播退出码(规范库自检=0)", c == 0)
        c, o = _cap(wfm.main, ["run", "--task", "gerber.guard", "--", str(BASE)]); record("W16", "run 传播子脚本的非 0 退出码(缺工艺声明→2)", c == 2)
        need_tasks = ("hw.calc", "sch.aesthetics", "rules.check", "pcb.snapshot", "pcb.placement", "pcb.holes", "pcb.routing", "pcb.power")
        record("W29", "workflow TASKS 覆盖全链路核心脚本且 rules.check 位于 P1/G3(布局前先定尺子)",
               all(t in wfm.TASKS for t in need_tasks) and wfm.TASKS["rules.check"][3] == "P1/G3",
               f"stage={wfm.TASKS.get('rules.check', ('','','','?'))[3]}")

    # release
    with tempfile.TemporaryDirectory() as td:
        d = _proj(td)
        c, o = _cap(rel.main, [str(d), "--version", "V1.0", "--gerber", "gerber.zip"])
        record("RL01", "门禁未确认 → 拒绝封存", c == 2 and "门禁未全部确认" in o)
        _confirm_all(d, ["process.json", "gerber.zip"], upto=4)
        _cap(wfm.main, ["confirm", str(d), "--gate", "G5", "--choice", "1", "--user-reply", "5 通过", "--bind", "process.json"])
        c, o = _cap(rel.main, [str(d), "--version", "V1.0", "--gerber", "gerber.zip"])
        record("RL02", "G5 没有绑定 Gerber 文件 → 拒绝（封存的必须是确认过的版本）", c == 2 and "没有绑定" in o)
    with tempfile.TemporaryDirectory() as td:
        d = _proj(td)
        _confirm_all(d, ["process.json", "gerber.zip", "bom.csv", "cpl.csv"])
        c, o = _cap(rel.main, [str(d), "--version", "V1.0", "--gerber", "gerber.zip", "--bom", "bom.csv"])
        record("RL03", "只给 BOM 不给坐标 → 拒绝（需成对交叉核对）", c == 2 and "成对" in o)
        c, o = _cap(rel.main, [str(d), "--version", "V1.0", "--gerber", "gerber.zip", "--bom", "bom.csv", "--cpl", "cpl.csv"])
        record("RL04", "完整齐备：默认预览，不写发布目录", c == 0 and "预览" in o and not (d / "release").exists())
        c, o = _cap(rel.main, [str(d), "--version", "V1.0", "--gerber", "gerber.zip", "--bom", "bom.csv", "--cpl", "cpl.csv", "--apply"])
        r = d / "release" / "V1.0"
        ok = c == 0 and (r / "manifest.json").exists() and (r / "README.txt").exists() and (r / "gerber.zip").exists()
        record("RL05", "--apply：封存成功，含 manifest/README/文件/复核报告", ok, o)
        if ok:
            man = json.loads((r / "manifest.json").read_text(encoding="utf-8"))
            hashes_ok = all(hashlib_sha(r / n) == v["sha256"] for n, v in man["files"].items())
            record("RL06", "manifest 的 sha256 与封存文件一致，含 5 道门禁留痕，声明未上传/未下单",
                   hashes_ok and len(man["gates"]) == 5 and "未上传" in man["statement"] and "未下单" in man["statement"])
            record("RL07", "复核报告随包保存", (r / "reports" / "gerber_guard.txt").exists() and (r / "reports" / "bom_cpl_guard.txt").exists())
        c, o = _cap(rel.main, [str(d), "--version", "V1.0", "--gerber", "gerber.zip", "--bom", "bom.csv", "--cpl", "cpl.csv", "--apply"])
        record("RL08", "同版本号再封存 → 拒绝覆盖", c == 2 and "拒绝覆盖" in o)
        c, o = _cap(rel.main, [str(d), "--version", "bad version!", "--gerber", "gerber.zip"])
        record("RL09", "非法版本号 → 拒绝", c == 2)
        (d / "gerber.zip").write_bytes((d / "gerber.zip").read_bytes() + b"x")
        c, o = _cap(rel.main, [str(d), "--version", "V1.1", "--gerber", "gerber.zip", "--bom", "bom.csv", "--cpl", "cpl.csv"])
        record("RL10", "确认之后 Gerber 被改动 → 拒绝（门禁连带 STALE）", c == 2 and ("STALE" in o or "修改过" in o))
    with tempfile.TemporaryDirectory() as td:
        files = load(BASE); files.pop("Gerber_BoardOutlineLayer.GKO")
        bad = Path(td) / "bad.zip"; dump(files, bad)
        d = _proj(td, gerber=bad)
        _confirm_all(d, ["process.json", "gerber.zip", "bom.csv", "cpl.csv"])
        c, o = _cap(rel.main, [str(d), "--version", "V1.0", "--gerber", "gerber.zip", "--bom", "bom.csv", "--cpl", "cpl.csv", "--apply"])
        record("RL11", "用户已确认但 Gerber 缺板框 → 封存时重新复核，仍拒绝", c != 0 and not (d / "release").exists())
    with tempfile.TemporaryDirectory() as td:
        d = _proj(td)
        outside = Path(td) / "outside.zip"; outside.write_bytes(b"x")
        _confirm_all(d, ["process.json", "gerber.zip"])
        c, o = _cap(rel.main, [str(d), "--version", "V1.0", "--gerber", str(outside)])
        record("RL12", "文件不在工程目录内 → 拒绝(无法被确认绑定)", c == 2 and "不在工程目录内" in o)
    with tempfile.TemporaryDirectory() as td:
        d = _proj(td, process={"layers": 2, "copper_oz": None})
        c, o = _cap(rel.main, [str(d), "--version", "V1.0", "--gerber", "gerber.zip"])
        record("RL13", "工艺声明 copper_oz=null → 拒绝(不猜工艺)", c == 2 and "copper_oz" in o)

    # drift
    by = sd.collect()
    pages = {}
    for (url, tier), items in by.items():
        if url.startswith("http") and tier in ("T1", "T2"):
            pages[url] = "<html><body>" + " ".join(q for _r, _k, q in items) + "</body></html>"
    def boom(u):
        raise RuntimeError("offline")
    out = sd.run(pages, fetcher=boom); cnt, code = sd.summarize(out)
    record("D01", "页面包含全部原文片段 → 无漂移，退出 0", code == 0 and cnt.get("OK", 0) > 0 and not cnt.get("DRIFT_SUSPECT"), str(cnt))
    items = [("X.RULE", "limit", "最小线宽 0.1234mm 共 5 档")]
    ok_ = sd.check_source("u", items, "<p>最小线宽 0.1234mm 共 5 档</p>")[0][2]
    drift = sd.check_source("u", items, "<p>最小线宽 0.2468mm 共 5 档</p>")[0][2]
    shell = sd.check_source("u", items, "<p>nothing here</p>")[0][2]
    record("D02", "单条规则：数值在→OK；数值被改(5 还在、0.1234 没了)→DRIFT_SUSPECT；全不在→UNREADABLE",
           (ok_, drift, shell) == ("OK", "DRIFT_SUSPECT", "UNREADABLE"), str((ok_, drift, shell)))
    _o, code2 = sd.summarize([("u", "FETCHED", [("X", "limit", "DRIFT_SUSPECT", ["0.1234"])])])
    record("D02b", "存在 DRIFT_SUSPECT → 退出码 1（提示人工核对，不自动改库）", code2 == 1)
    p3 = {u: "<html><body>JS rendering shell</body></html>" for u in pages}
    out = sd.run(p3, fetcher=boom); cnt, code = sd.summarize(out)
    record("D03", "页面是空壳(JS渲染) → UNREADABLE，退出 2，不得报'无漂移'", code == 2 and cnt.get("UNREADABLE", 0) > 0, str(cnt))
    out = sd.run({}, fetcher=boom); cnt, code = sd.summarize(out)
    record("D04", "抓取失败 → UNREACHABLE，退出 2", code == 2 and cnt.get("UNREACHABLE", 0) > 0, str(cnt))
    record("D05", "数值归一化：0.10 与 0.1 视为同一数", "0.1" in sd.number_set("线宽 0.10mm") and "0.1" in sd.number_set("0.1mm"))
    record("D06", "HTML 标签/脚本被剔除，仅比对可见文本", "secret" not in sd.html_to_text("<script>var a='secret'</script><p>0.1mm</p>"))
    record("D07", "T0 来源(本机API)不联网，不出现在检测清单里", all(u.startswith("http") for u, _s, _r in sd.run(pages, fetcher=boom)))


# ───────────────────────── 防泄露 / 夹具可复现 / 真实文件回归(可选) ─────────────────────────
# Use generic leak signatures: never include real-person names, private paths or IDs in public tests.
def test_privacy_and_fixtures():
    sys.path.insert(0, str(ROOT / "tools"))
    import privacy_scan
    hits = privacy_scan.scan_tree(ROOT)
    record("B08", "防泄露：全包（含 HTML / ZIP / UTF-16 CSV）无常见密钥、邮箱、内网地址与个人绝对路径", not hits,
           "; ".join(f"{name}: {rule}" for name, rule in hits[:6]))
    # 夹具必须由生成器逐字节复现
    sys.path.insert(0, str(ROOT / "tools"))
    import make_fixtures as mf
    bad = [n for n, fn in mf.FIXTURES.items() if not (FIX / n).exists() or (FIX / n).read_bytes() != fn()]
    record("B09", "夹具可复现：磁盘文件与 tools/make_fixtures.py 生成结果逐字节一致", not bad, str(bad))
    # 合成夹具必须自称合成（防止有人把真实文件塞回 fixtures）
    man = json.loads((FIX / "MANIFEST.json").read_text(encoding="utf-8"))
    extra = sorted(p.name for p in FIX.iterdir() if p.name != "MANIFEST.json" and p.name not in man["files"])
    record("B10", "fixtures 目录里没有清单之外的文件", not extra, str(extra))


def test_real_fixtures():
    d = os.environ.get("JLCEDA_REAL_FIXTURES")
    if not d:
        return
    d = Path(d)
    g = lambda n: (d / n) if (d / n).exists() else None  # noqa: E731
    proc = g("process_2layer_1oz.json") or PROC
    new, old, rb, rc_ = g("real_new_export.zip"), g("real_old_unrouted.zip"), g("real_bom_utf16.csv"), g("real_cpl_utf16.csv")
    if new:
        c, o = run_guard(load(new), process=proc)
        record("X01", "[真实] 新导出包：无阻断，板框闭合", c == 0 and "GB.OUTLINE.CLOSED" in o and "【阻断级】" not in o, o[-200:])
        f = dict(load(new)); f.pop("Gerber_BoardOutlineLayer.GKO")
        c, o = run_guard(f, process=proc)
        record("X02", "[真实] 删板框 → 阻断（缺陷注入对真实文件同样有效）", c == 1 and "GB.FILE.REQUIRED" in o)
    if old:
        c, o = run_guard(load(old), process=proc)
        record("X03", "[真实] 旧版未布线包：不误报阻断，且提示走线缺失", c == 0 and "【阻断级】" not in o and "GB.TRACK.NONE" in o, o[-200:])
    if rb and rc_ and new:
        c, o = _cap(bg.main, ["check", "--bom", str(rb), "--cpl", str(rc_), "--gerber", str(new)])
        record("X04", "[真实] 原生 BOM+坐标：无阻断、位号集合一致、坐标不超板", c == 0 and "X.BOM_CPL.SET" in o and "【阻断级】" not in o, o[-200:])
        with tempfile.TemporaryDirectory() as td:
            for src, kind in ((rb, "bom"), (rc_, "cpl")):
                bg.normalize(src, Path(td) / f"{kind}.csv", kind)
            c, o = _cap(bg.main, ["check", "--bom", str(Path(td) / "bom.csv"), "--cpl", str(Path(td) / "cpl.csv"), "--gerber", str(new)])
        record("X05", "[真实] 规范化后的 BOM+坐标：仍无阻断", c == 0 and "【阻断级】" not in o)


def test_skill_spec():
    """对照公开 Agent Skills 规范校验本包结构（tools/validate_skill.py）。"""
    sys.path.insert(0, str(ROOT / "tools"))
    import validate_skill as vs
    R, code = vs.validate(ROOT)
    bad = [f"{r} [{d}]" for r, ok, d in R if not ok]
    record("V01", f"符合 Agent Skills 规范（{len(R)} 项检查）", code == 0, "; ".join(bad[:4]))
    # 校验器自身可靠性：几类典型违规必须被抓到（防止校验器退化成永远通过）
    import shutil as _sh
    def mutate(f):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / ROOT.name
            _sh.copytree(ROOT, d, ignore=_sh.ignore_patterns("__pycache__", "out"))
            p = d / "SKILL.md"
            p.write_bytes(f(p.read_bytes().decode("utf-8")).encode("utf-8"))
            return vs.validate(d)[1]
    nl, sl = chr(10), chr(0x2f)
    record("V02", "校验器能抓到：frontmatter 里混入字面量 /n（本包曾真实出现）", mutate(lambda s: s.replace("metadata:" + nl, "metadata:" + sl + "n")) != 0)
    record("V03", "校验器能抓到：name 含大写", mutate(lambda s: s.replace("name: ai-jlceda", "name: Bad-Name")) != 0)
    record("V04", "校验器能抓到：description 超 1024 字符", mutate(lambda s: re.sub(r"(description: .+)", lambda m: m.group(1) + "x" * 900, s, count=1)) != 0)
    record("V05", "校验器能抓到：规范外的顶层字段", mutate(lambda s: s.replace("license: MIT", "license: MIT" + nl + "version: 1")) != 0)
    record("V06", "校验器能抓到：SKILL.md 含 CRLF", mutate(lambda s: s.replace(nl, chr(13) + nl)) != 0)

# ───────────────────────── CLI 红线 / 无裸阈值 ─────────────────────────
def test_guard_and_lint():
    for api in ("placePcbOrder", "placeSmtComponentsOrder", "placeComponentsOrder"):
        try:
            cc.guard(f"return await eda.pcb_ManufactureData.{api}(false,true);")
            record(f"C-{api[:9]}", f"CLI 红线：拦截 {api}", False)
        except cc.BridgeError:
            record(f"C-{api[:9]}", f"CLI 红线：拦截 {api}", True)
    try:
        cc.guard("return await eda.pcb_Drc.check(true,false,true);")
        record("C04", "CLI 红线不误伤正常代码(DRC)", True)
    except cc.BridgeError:
        record("C04", "CLI 红线不误伤正常代码(DRC)", False)
    for api in ("getPdfFile", "getSvgFile", "getPngFile"):
        try:
            cc.guard(f"return await eda.x.{api}('a');")
            record(f"C-{api[:7]}", f"CLI 防卡死：默认拦截 {api}", False)
        except cc.BridgeError:
            try:
                cc.guard(f"return await eda.x.{api}('a');", allow_hang=True)
                record(f"C-{api[:7]}", f"CLI 防卡死：默认拦截 {api}，allow_hang 可放行", True)
            except cc.BridgeError:
                record(f"C-{api[:7]}", f"CLI 防卡死：默认拦截 {api}，allow_hang 可放行", False)
    record("C05", "CLI 分批：25 个对象按 12 一批 → 3 批", [len(x) for x in cc.chunks(list(range(25)), 12)] == [12, 12, 1])
    # CLI 环境清理：宿主注入的 Electron 变量必须被去掉（否则 EDA 主程序被当 node 跑）
    old = {k: os.environ.get(k) for k in ("ELECTRON_RUN_AS_NODE", "NODE_OPTIONS")}
    try:
        os.environ["ELECTRON_RUN_AS_NODE"] = "1"
        os.environ["NODE_OPTIONS"] = "--require=x.cjs"
        cleaned = cc._clean_env()
        record("C06", "CLI 环境清理：去掉 ELECTRON_RUN_AS_NODE/NODE_OPTIONS",
               "ELECTRON_RUN_AS_NODE" not in cleaned and "NODE_OPTIONS" not in cleaned)
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    # CLI 探测：找不到时必须是 BridgeError（明确报错），不能静默返回空
    old_cli = os.environ.get("JLCEDA_CLI")
    try:
        os.environ["JLCEDA_CLI"] = "/nonexistent/path/lceda-pro"
        try:
            cc.find_cli()
            record("C07", "CLI 探测：JLCEDA_CLI 指向不存在时报错", False)
        except cc.BridgeError:
            record("C07", "CLI 探测：JLCEDA_CLI 指向不存在时报错", True)
    finally:
        if old_cli is None:
            os.environ.pop("JLCEDA_CLI", None)
        else:
            os.environ["JLCEDA_CLI"] = old_cli
    # export_gerber 拒绝覆盖（不需要 Bridge 在线）
    import export_gerber as eg
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "x.zip"; p.write_bytes(b"x")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = eg.main(["--out", str(p)])
        record("B06", "export_gerber 拒绝覆盖已有文件", code == 2 and "拒绝覆盖" in err.getvalue())
    # 无裸阈值 lint：脚本内不允许出现带小数点的数字字面量（物理换算常数除外）
    allow = {"25.4", "0.0254", "1.0", "0.0", "1.5"}
    offenders = []
    for py in sorted((ROOT / "scripts").glob("*.py")):
        for ln, line in enumerate(py.read_text(encoding="utf-8").splitlines(), 1):
            code_part = line.split("#")[0]
            if code_part.strip().startswith(('"""', "'''", '"', "'")) or "timeout" in code_part or "'''" in code_part:
                continue
            for m in re.finditer(r"(?<![\w.\"'])(\d+\.\d+)(?![\w.\"'])", re.sub(r"\"[^\"]*\"|'[^']*'", "", code_part)):
                if m.group(1) not in allow:
                    offenders.append(f"{py.name}:{ln}:{m.group(1)}")
    record("B07", "scripts/ 内无裸工艺阈值", not offenders, "; ".join(offenders[:6]))


# ───────────────────────── 门禁撤销 / 越界绑定 / 坏文件 ─────────────────────────
def _gates(so):
    """从 status 输出里取每个门禁的状态行：{'G1': '  G1 原理图  PENDING ...'}。"""
    out = {}
    for line in so.splitlines():
        s = line.strip()
        if s.startswith("G") and " " in s and s.split()[0] in [g for g, _n in wfm.GATES]:
            out[s.split()[0]] = line
    return out


def test_gate_revocation():
    # 占位符原话不得通过（红线：确认必须是用户原话，Agent 不得代填）
    with tempfile.TemporaryDirectory() as td:
        d = _proj(td)
        bad = []
        for r in ("<用户原话>", "TODO", "...", "用户原话", "待确认", "【用户回复】"):
            c, o = _cap(wfm.main, ["confirm", str(d), "--gate", "G1", "--choice", "1",
                                   "--user-reply", r, "--bind", "process.json"])
            if not (c == 2 and "占位符" in o):
                bad.append(f"{r!r}→{c}")
        record("W27", "占位符原话(<用户原话>/TODO/.../待确认) → BLOCKED(2)，不得当作用户确认",
               not bad, "; ".join(bad))
        c, o = _cap(wfm.main, ["confirm", str(d), "--gate", "G1", "--choice", "1",
                               "--user-reply", "这版原理图我确认了，可以进布局", "--bind", "process.json"])
        record("W28", "真实原话仍可通过（不过度拦截）", c == 0 and "通过" in o, o[:120])
    with tempfile.TemporaryDirectory() as td:
        d = _proj(td)
        _confirm_all(d, ["process.json", "gerber.zip", "bom.csv", "cpl.csv"])
        c, o = _cap(wfm.main, ["confirm", str(d), "--gate", "G1", "--choice", "2", "--user-reply", "这里还要改"])
        _c, so = _cap(wfm.main, ["status", str(d)])
        gs = _gates(so)
        record("W17", "门禁撤销：G1 通过后记 2 → G1 回到 PENDING，其后门禁连带失效",
               c == 0 and "PENDING" in gs.get("G1", "") and all("CONFIRMED" not in gs.get(g, "") for g in ("G2", "G3", "G4", "G5")),
               so)
        c2, o2 = _cap(rel.main, [str(d), "--version", "V1.0", "--gerber", "gerber.zip", "--bom", "bom.csv", "--cpl", "cpl.csv"])
        record("W18", "撤销后不得凭更早的通过记录封存：release 退出码 2",
               c2 == 2 and "门禁未全部确认" in o2, o2[:200])
        record("W18b", "撤销后封存不得落地（release 目录不生成）", not (d / "release").exists())
    with tempfile.TemporaryDirectory() as td:
        d = _proj(td)
        _confirm_all(d, ["process.json", "gerber.zip", "bom.csv", "cpl.csv"])
        c, o = _cap(wfm.main, ["confirm", str(d), "--gate", "G1", "--choice", "3", "--user-reply", "先暂停"])
        _c, so = _cap(wfm.main, ["status", str(d)])
        gs = _gates(so)
        record("W19", "门禁撤销：G1 通过后记 3(暂停) → 同样回到 PENDING，后续门禁连带失效",
               c == 0 and "PENDING" in gs.get("G1", "") and "暂停" in gs.get("G1", "")
               and all("CONFIRMED" not in gs.get(g, "") for g in ("G2", "G3", "G4", "G5")), so)
        c2, o2 = _cap(rel.main, [str(d), "--version", "V1.0", "--gerber", "gerber.zip", "--bom", "bom.csv", "--cpl", "cpl.csv"])
        record("W19b", "记 3(暂停) 后 release 同样拒绝封存", c2 == 2 and "门禁未全部确认" in o2, o2[:160])
    # 撤销后重新确认 → 恢复 CONFIRMED（门禁不能被永久锁死）
    with tempfile.TemporaryDirectory() as td:
        d = _proj(td)
        _confirm_all(d, ["process.json"])
        _cap(wfm.main, ["confirm", str(d), "--gate", "G1", "--choice", "2", "--user-reply", "改"])
        c, o = _cap(wfm.main, ["confirm", str(d), "--gate", "G1", "--choice", "1", "--user-reply", "重新确认通过", "--bind", "process.json"])
        _c, so = _cap(wfm.main, ["status", str(d)])
        gs = _gates(so)
        record("W20", "撤销后重新 --choice 1 → G1 恢复 CONFIRMED（不被永久锁死）",
               c == 0 and "CONFIRMED" in gs.get("G1", ""), so)
    # --bind 越出工程目录 → BLOCKED
    with tempfile.TemporaryDirectory() as td:
        d = _proj(td)
        (Path(td) / "outside.txt").write_text("x", encoding="utf-8")
        c, o = _cap(wfm.main, ["confirm", str(d), "--gate", "G1", "--choice", "1", "--user-reply", "1", "--bind", "../outside.txt"])
        record("W21", "--bind ../outside.txt → BLOCKED（不得越出工程目录）", c == 2 and "BLOCKED" in o, o[:160])
        c, o = _cap(wfm.main, ["confirm", str(d), "--gate", "G1", "--choice", "1", "--user-reply", "1",
                               "--bind", str(Path(td) / "outside.txt")])
        record("W22", "--bind 绝对路径 → BLOCKED（只接受工程目录内相对路径）", c == 2 and "BLOCKED" in o, o[:160])
    # workflow.json 坏了 → status 返回 2，不抛 traceback
    for tid, name, mangle in (
        ("W23", "workflow.json 是非法 JSON → status 返回 2，不 traceback",
         lambda w: "{ 非法 JSON"),
        ("W24", "workflow.json 缺 confirmations → status 返回 2，不 traceback",
         lambda w: json.dumps({k: v for k, v in w.items() if k != "confirmations"})),
        ("W25", "workflow.json 缺 project → status 返回 2，不 traceback",
         lambda w: json.dumps({k: v for k, v in w.items() if k != "project"})),
    ):
        with tempfile.TemporaryDirectory() as td:
            d = _proj(td)
            (d / "workflow.json").write_text(mangle(json.loads((d / "workflow.json").read_text(encoding="utf-8"))), encoding="utf-8")
            c, o = _cap(wfm.main, ["status", str(d)])
            record(tid, name, c == 2 and "Traceback" not in o, o[:200])
    # run 不改 cwd（继承调用者目录）
    class _FakeRun:
        cwd = None

        def run(self, cmd, **kw):
            self.cwd = os.getcwd()

            class _R:
                returncode = 0
            return _R()

    with tempfile.TemporaryDirectory() as td:
        fr = _FakeRun()
        old_sub = wfm.subprocess
        old_cwd = os.getcwd()
        wfm.subprocess = fr
        os.chdir(td)
        try:
            _cap(wfm.main, ["run", "--task", "spec.validate"])
        finally:
            os.chdir(old_cwd)
            wfm.subprocess = old_sub
        same_dir = False
        if fr.cwd:
            try:
                same_dir = os.path.samefile(fr.cwd, td)
            except OSError:
                same_dir = fr.cwd == os.path.realpath(td) or fr.cwd == str(Path(td).resolve())
        record("W26", "run 不改 cwd：子进程继承调用者目录（不跳到 skill 根目录）",
               same_dir, f"cwd={fr.cwd}")


# ───────────────────────── release 加固 ─────────────────────────
def test_release_hardening():
    with tempfile.TemporaryDirectory() as td:
        d = _proj(td)
        _confirm_all(d, ["process.json", "gerber.zip", "bom.csv", "cpl.csv"])
        err = None
        try:
            c, o = _cap(rel.main, [str(d), "--version", "V1.0", "--gerber", "gerber.zip", "--bom", "bom.csv",
                                    "--cpl", "cpl.csv", "--extra", "bom.csv"])
        except Exception as e:  # noqa: BLE001 — 曾经的 IndexError 必须被这条断言抓住
            c, o, err = -1, "", repr(e)
        record("RL14", "同一文件被重复指定(--bom bom.csv --extra bom.csv) → BLOCKED(2)，不得抛 IndexError",
               err is None and c == 2 and "重复指定" in o, err or o[:200])
    with tempfile.TemporaryDirectory() as td:
        d = _proj(td)
        (d / "backup").mkdir()
        shutil.copy2(d / "gerber.zip", d / "backup" / "gerber.zip")
        _confirm_all(d, ["process.json", "gerber.zip", "backup/gerber.zip", "bom.csv", "cpl.csv"])
        c, o = _cap(rel.main, [str(d), "--version", "V1.0", "--gerber", "gerber.zip", "--extra", "backup/gerber.zip"])
        record("RL15", "不同目录的同名文件(gerber.zip 与 backup/gerber.zip) → BLOCKED(2)（落盘会互相覆盖）",
               c == 2 and "重名冲突" in o, o[:220])
    with tempfile.TemporaryDirectory() as td:
        d = _proj(td)
        _confirm_all(d, ["process.json", "gerber.zip", "bom.csv", "cpl.csv"])
        c, o = _cap(rel.main, [str(d), "--version", "V1.0", "--gerber", "gerber.zip", "--bom", "bom.csv",
                                "--cpl", "cpl.csv", "--apply"])
        r = d / "release" / "V1.0"
        leaks = []
        if c == 0:
            for rp in sorted((r / "reports").glob("*.txt")):
                t = rp.read_text(encoding="utf-8")
                for cand in (str(d), str(d.resolve()), str(d.parent), str(d.parent.resolve())):
                    if cand and cand in t:
                        leaks.append(f"{rp.name}:{cand}")
        record("RL16", "封存报告里不得出现工程目录的绝对路径（本机路径已替换为包内相对名）",
               c == 0 and not leaks, "; ".join(leaks) or o[:200])
        if c == 0:
            man = json.loads((r / "manifest.json").read_text(encoding="utf-8"))
            rchk = man.get("recheck", {})
            record("RL17", "manifest 记录 recheck(mode/uncovered/note)：未评估项不得被当成通过",
                   bool(rchk.get("mode")) and isinstance(rchk.get("uncovered"), list) and bool(rchk.get("note")), str(rchk)[:160])
    with tempfile.TemporaryDirectory() as td:
        d = _proj(td)
        (d / "workflow.json").write_text("{ 非法", encoding="utf-8")
        err = None
        try:
            c, o = _cap(rel.main, [str(d), "--version", "V1.0", "--gerber", "gerber.zip"])
        except Exception as e:  # noqa: BLE001
            c, o, err = -1, "", repr(e)
        record("RL18", "release 遇到坏的 workflow.json → 退出码 2，不 traceback",
               err is None and c == 2 and "Traceback" not in o, err or o[:200])
    with tempfile.TemporaryDirectory() as td:
        d = _proj(td)
        _confirm_all(d, ["process.json", "gerber.zip", "bom.csv", "cpl.csv"])
        (d / "release").mkdir()
        os.chmod(d / "release", 0o555)
        probe = d / "release" / "_chmod_probe"
        chmod_enforced = True
        try:
            probe.mkdir()
            probe.rmdir()
            chmod_enforced = False
        except OSError:
            chmod_enforced = True
        err = None
        try:
            if not chmod_enforced:
                os.chmod(d / "release", 0o755)
                (d / "release").rmdir()
                (d / "release").write_text("blocker", encoding="utf-8")
            try:
                c, o = _cap(rel.main, [str(d), "--version", "V9.9", "--gerber", "gerber.zip", "--bom", "bom.csv",
                                        "--cpl", "cpl.csv", "--apply"])
            except Exception as e:  # noqa: BLE001 — 写盘失败必须被 OSError 兜底，不得外抛
                c, o, err = -1, "", repr(e)
            leftover = (d / "release").is_dir() and (d / "release" / "V9.9").exists()
        finally:
            if (d / "release").is_dir():
                os.chmod(d / "release", 0o755)
        record("RL19", "封存目标父目录只读 → BLOCKED(2) 且不留半成品，不 traceback",
               err is None and c == 2 and not leftover, err or o[:200])


# ───────────────────────── Gerber 几何检查（铜到板边 / 阻焊桥）─────────────────────────
def _gcli(ext, pads, pad_ap):
    """造一个最小 Gerber 层文本：pads=中心坐标列表，pad_ap=ADD 定义。"""
    hdr = "%FSLAX45Y45*%\n%MOMM*%\n"
    body = "".join(f"G01X{int(round(x*100000))}Y{int(round(y*100000))}D03*\n" for x, y in pads)
    return hdr + pad_ap + "G54D10*\n" + body + "M02*\n"


def _gnc_pkg(copper_pads, mask_pads, board=(0, 0, 20, 20)):
    """最小 2 层包：板框 board=(x,y,w,h)；copper/mask 用 C,1.0 与 C,1.2。"""
    x, y, w, h = board
    c = lambda mm: int(round(mm * 100000))  # noqa: E731
    gko = ("%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,0.1*%\nG54D10*\n"
           f"G01X{c(x)}Y{c(y)}D02*\nG01X{c(x+w)}Y{c(y)}D01*\nG01X{c(x+w)}Y{c(y+h)}D01*\n"
           f"G01X{c(x)}Y{c(y+h)}D01*\nG01X{c(x)}Y{c(y)}D01*\nM02*\n")
    gtl = _gcli("GTL", copper_pads, "%ADD10C,1.0*%\n")
    gts = _gcli("GTS", mask_pads, "%ADD10C,1.2*%\n")
    d = {"Gerber_TopLayer.GTL": gtl, "Gerber_BottomLayer.GBL": gtl, "Gerber_BoardOutlineLayer.GKO": gko,
         "Gerber_TopSolderMaskLayer.GTS": gts, "Gerber_BottomSolderMaskLayer.GBS": gts}
    return {k: v.encode("utf-8") for k, v in d.items()}


def _gstat(pkg, proc=None):
    proc = proc or {"layers": 2, "copper_oz": 1}
    _items, meas, _notes, _inf = gg.check_package(pkg, proc)
    res = sc.evaluate(proc, meas, [(sc.load_json(sc.DATA / "jlc-pcb-capabilities.json"), "pcb")])[0]
    return meas, {r["rule_id"]: r["status"] for r in res}


def test_gerber_geometry():
    # 铜到板边：板 20x20，焊盘直径 1.0；x=5 距左板边 4.5mm，x=0.4 边缘为 -0.1 → 0
    meas, st = _gstat(_gnc_pkg([(5, 10)], [(5, 10)]))
    record("GG01", "铜到板边足够(焊盘 x=5,距边 4.5mm) → PBC.EDGE.ROUTED PASS",
           st.get("PCB.EDGE.ROUTED") == "PASS", f"{meas.get('min_copper_to_edge')} {st.get('PCB.EDGE.ROUTED')}")
    meas, st = _gstat(_gnc_pkg([(0.4, 10)], [(0.4, 10)]))
    record("GG02", "焊盘贴板边(x=0.4,边缘-0.1) → EDGE.ROUTED BLOCK",
           st.get("PCB.EDGE.ROUTED") == "BLOCK", f"{meas.get('min_copper_to_edge')} {st.get('PCB.EDGE.ROUTED')}")
    # 阻焊桥：焊盘开窗 1.2 宽；间距 3 → 桥 1.8 PASS；间距 1.25 → 桥 0.05 BLOCK
    meas, st = _gstat(_gnc_pkg([(5, 10), (8, 10)], [(5, 10), (8, 10)]), {"layers": 2, "copper_oz": 1, "mask_color": "green"})
    record("GG03", "阻焊桥足够(开窗间距3,桥1.8mm) → MASK.BRIDGE PASS",
           st.get("PCB.MASK.BRIDGE_1OZ_COLOR") == "PASS", f"{meas.get('min_mask_bridge')} {st}")
    meas, st = _gstat(_gnc_pkg([(5, 10), (5, 10)], [(5, 10), (6.25, 10)]), {"layers": 2, "copper_oz": 1, "mask_color": "green"})
    record("GG04", "阻焊桥过窄(开窗间距1.25,桥0.05mm) → MASK.BRIDGE WARN（本 skill 把阻焊桥当风险提示而非硬阻断）",
           st.get("PCB.MASK.BRIDGE_1OZ_COLOR") == "WARN", f"{meas.get('min_mask_bridge')} {st.get('PCB.MASK.BRIDGE_1OZ_COLOR')}")
    # 过孔开窗不得算进焊盘阻焊桥（官方定义为“焊盘间距”）：Via 段开窗贴焊盘
    hdr = "%FSLAX45Y45*%\n%MOMM*%\n"
    gko = ("%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,0.1*%\nG54D10*\n"
           "G01X0Y0D02*\nG01X2000000Y0D01*\nG01X2000000Y2000000D01*\nG01X0Y2000000D01*\nG01X0Y0D01*\nM02*\n")
    gtl = hdr + "%ADD10C,1.0*%\nG54D10*\nG01X500000Y1000000D03*\nM02*\n"
    gts = (hdr + "%ADD10C,1.2*%\n%ADD11C,0.8*%\nG04 Pad Start*\nG54D10*\nG01X500000Y1000000D03*\n"
           "G04 Via Start*\nG54D11*\nG01X600000Y1000000D03*\nM02*\n")
    pkg = {k: v.encode("utf-8") for k, v in {
        "Gerber_TopLayer.GTL": gtl, "Gerber_BottomLayer.GBL": gtl, "Gerber_BoardOutlineLayer.GKO": gko,
        "Gerber_TopSolderMaskLayer.GTS": gts, "Gerber_BottomSolderMaskLayer.GBS": gts}.items()}
    meas, st = _gstat(pkg)
    record("GG05", "过孔(Via)开窗贴焊盘不得误报焊盘阻焊桥（官方定义=焊盘间距）",
           st.get("PCB.MASK.BRIDGE_1OZ_COLOR") in ("PASS", "NEEDS_EVIDENCE", None)
           and (meas.get("min_mask_bridge") is None or meas.get("min_mask_bridge") >= 0.1),
           f"{meas.get('min_mask_bridge')} {st.get('PCB.MASK.BRIDGE_1OZ_COLOR')}")
    # 基线夹具：min_copper_to_edge / min_mask_bridge 应已反推，不再列为 uncovered
    import zipfile as _zf
    with _zf.ZipFile(BASE) as z:
        files = {n: z.read(n) for n in z.namelist()}
    _items, meas, _notes, _inf = gg.check_package(files, json.loads((BASE.parent / "process_2layer_1oz.json").read_text(encoding="utf-8")))
    record("GG06", "基线夹具反推出 min_copper_to_edge 与 min_mask_bridge",
           "min_copper_to_edge" in meas and "min_mask_bridge" in meas,
           f"{meas.get('min_copper_to_edge')}/{meas.get('min_mask_bridge')}")
    record("GG07", "铜到板边/阻焊桥已移出 uncovered 清单",
           not any("min_copper_to_edge" in u or "min_mask_bridge" in u for u in gg.UNCOVERED), str(gg.UNCOVERED))


def _gnc_pkg_drl(via_dia, pad_dia, with_via_file=True):
    """带 DRL 的最小包：板 20x20，1 个孔在 (10,10)，铜层焊盘 pad_dia。"""
    hdr = "%FSLAX45Y45*%\n%MOMM*%\n"
    gko = ("%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,0.1*%\nG54D10*\n"
           "G01X0Y0D02*\nG01X2000000Y0D01*\nG01X2000000Y2000000D01*\nG01X0Y2000000D01*\nG01X0Y0D01*\nM02*\n")
    gtl = hdr + "%ADD10C," + pad_dia + "*%\nG54D10*\nG01X1000000Y1000000D03*\nM02*\n"
    gts = hdr + "%ADD10C,0.5*%\nG54D10*\nG01X1000000Y1000000D03*\nM02*\n"
    drl = (";TYPE=PLATED\nM48\nMETRIC,LZ,0000.00000\nT01C" + via_dia + "\n%\nG05\nG90\nT01\nX10Y10\nM30\n")
    d = {"Gerber_TopLayer.GTL": gtl, "Gerber_BottomLayer.GBL": gtl, "Gerber_BoardOutlineLayer.GKO": gko,
         "Gerber_TopSolderMaskLayer.GTS": gts, "Gerber_BottomSolderMaskLayer.GBS": gts,
         "Drill_PTH_Through.DRL": drl}
    if with_via_file:
        d["Drill_PTH_Through_Via.DRL"] = drl
    return {k: v.encode("utf-8") for k, v in d.items()}


def test_annular_ring():
    meas, st = _gstat(_gnc_pkg_drl("0.3", "0.61"))
    record("GG08", "过孔外径-孔径=0.31 → VIA.RING_MIN PASS",
           st.get("PCB.VIA.RING_MIN") == "PASS" and meas.get("min_via_outer_minus_drill") == 0.31,
           f"{meas.get('min_via_outer_minus_drill')} {st.get('PCB.VIA.RING_MIN')}")
    meas, st = _gstat(_gnc_pkg_drl("0.3", "0.35"))
    record("GG09", "过孔外径-孔径=0.05(<0.1) → VIA.RING_MIN BLOCK",
           st.get("PCB.VIA.RING_MIN") == "BLOCK", f"{meas.get('min_via_outer_minus_drill')} {st.get('PCB.VIA.RING_MIN')}")
    meas, _st = _gstat(_gnc_pkg_drl("0.3", "0.61", with_via_file=False))
    record("GG10", "无 *_Via.DRL 时不反推插件孔焊环（避免把过孔当插件孔误报 0.15mm 焊环）",
           "min_th_annular" not in meas, str(meas.get("min_th_annular")))
    import zipfile as _zf
    with _zf.ZipFile(BASE) as z:
        files = {n: z.read(n) for n in z.namelist()}
    _i, meas, _n, _inf = gg.check_package(files, json.loads((BASE.parent / "process_2layer_1oz.json").read_text(encoding="utf-8")))
    record("GG11", "基线夹具反推 min_via_outer_minus_drill（过孔 0.61 vs 孔 0.305）",
           meas.get("min_via_outer_minus_drill") == 0.3049, str(meas.get("min_via_outer_minus_drill")))


def _gnc_pkg_silk(silk_x):
    """板 20x20，焊盘在 (10,10) 开窗 1.2；丝印竖线在 silk_x（线宽 0.15）。"""
    c = lambda mm: int(round(mm * 100000))  # noqa: E731
    hdr = "%FSLAX45Y45*%\n%MOMM*%\n"
    gko = (hdr + "%ADD10C,0.1*%\nG54D10*\nG01X0Y0D02*\nG01X2000000Y0D01*\n"
           "G01X2000000Y2000000D01*\nG01X0Y2000000D01*\nG01X0Y0D01*\nM02*\n")
    gtl = hdr + "%ADD10C,1.0*%\nG54D10*\nG01X1000000Y1000000D03*\nM02*\n"
    gts = hdr + "%ADD10C,1.2*%\nG54D10*\nG01X1000000Y1000000D03*\nM02*\n"
    gto = (hdr + "%ADD10C,0.15*%\nG54D10*\nG01X" + str(c(silk_x)) + "Y900000D02*\nG01X"
           + str(c(silk_x)) + "Y1100000D01*\nM02*\n")
    d = {"Gerber_TopLayer.GTL": gtl, "Gerber_BottomLayer.GBL": gtl, "Gerber_BoardOutlineLayer.GKO": gko,
         "Gerber_TopSolderMaskLayer.GTS": gts, "Gerber_BottomSolderMaskLayer.GBS": gts,
         "Gerber_TopSilkscreenLayer.GTO": gto}
    return {k: v.encode("utf-8") for k, v in d.items()}


def test_silk_to_pad():
    proc = {"layers": 2, "copper_oz": 1, "mask_color": "green"}
    meas, st = _gstat(_gnc_pkg_silk(12.0), proc)
    record("GG12", "丝印距焊盘边缘约 1.3mm → SILK.TO_PAD PASS",
           st.get("PCB.SILK.TO_PAD") == "PASS" and meas.get("min_silk_to_pad", 0) > 1,
           f"{meas.get('min_silk_to_pad')} {st.get('PCB.SILK.TO_PAD')}")
    meas, st = _gstat(_gnc_pkg_silk(10.0), proc)
    record("GG13", "丝印压在焊盘上 → 间隙按 0 → SILK.TO_PAD WARN（工厂会掏空丝印）",
           st.get("PCB.SILK.TO_PAD") == "WARN" and meas.get("min_silk_to_pad") == 0,
           f"{meas.get('min_silk_to_pad')} {st.get('PCB.SILK.TO_PAD')}")
    import zipfile as _zf
    with _zf.ZipFile(BASE) as z:
        files = {n: z.read(n) for n in z.namelist()}
    _i, meas, _n, _inf = gg.check_package(files, json.loads((BASE.parent / "process_2layer_1oz.json").read_text(encoding="utf-8")))
    record("GG14", "基线夹具反推 min_silk_to_pad",
           "min_silk_to_pad" in meas, str(meas.get("min_silk_to_pad")))
    record("GG15", "丝印到焊盘已移出 uncovered 清单",
           not any("min_silk_to_pad" in u for u in gg.UNCOVERED), str(gg.UNCOVERED))


def test_arc_and_round_pad():
    """真实板验证发现的回归：圆弧被当直线、圆形开窗用外接框误报。"""
    # 1) 圆弧离散：半圆板框（半径 5，圆心 (5,5)），外接应为 10x10 而非 5x10
    hdr = "%FSLAX45Y45*%\n%MOMM*%\n"
    # 起点 (0,5) 逆时针经 (10,5) 到 (0,5)：I/J 相对起点 = (5,0)
    gko = (hdr + "%ADD10C,0.1*%\nG54D10*\nG01X0Y500000D02*\n"
           "G03X1000000Y500000I500000J0D01*\n"   # 下半圆 (0,5)→(10,5)，圆心(5,5)
           "G03X0Y500000I-500000J0D01*\n"         # 上半圆 (10,5)→(0,5)
           "M02*\n")
    gtl = hdr + "%ADD10C,0.5*%\nG54D10*\nG01X500000Y500000D03*\nM02*\n"
    gts = hdr + "%ADD10C,0.6*%\nG54D10*\nG01X500000Y500000D03*\nM02*\n"
    pkg = {k: v.encode() for k, v in {
        "Gerber_TopLayer.GTL": gtl, "Gerber_BottomLayer.GBL": gtl, "Gerber_BoardOutlineLayer.GKO": gko,
        "Gerber_TopSolderMaskLayer.GTS": gts, "Gerber_BottomSolderMaskLayer.GBS": gts}.items()}
    _i, meas, _n, _inf = gg.check_package(pkg, {"layers": 2, "copper_oz": 1})
    record("GG16", "半圆板框的圆弧必须离散：外接 10x10 而非把弧当直线(10x0)",
           abs(meas.get("board_w", 0) - 10) < 0.2 and abs(meas.get("board_h", 0) - 10) < 0.2,
           f"{meas.get('board_w')} x {meas.get('board_h')}")
    # 2) 圆形开窗斜向排列：圆心距 1.25、直径 1.1 → 真实间距 0.15，外接框会误判为 0
    gts2 = (hdr + "%ADD10C,1.1*%\nG54D10*\nG01X100000Y100000D03*\n"
            "G01X162500Y208250D03*\nM02*\n")  # 中心距 sqrt(0.625²+1.0825²)=1.25
    pkg2 = {k: v.encode() for k, v in {
        "Gerber_TopLayer.GTL": gtl, "Gerber_BottomLayer.GBL": gtl, "Gerber_BoardOutlineLayer.GKO": gko,
        "Gerber_TopSolderMaskLayer.GTS": gts2, "Gerber_BottomSolderMaskLayer.GBS": gts2}.items()}
    _i, meas2, _n, _inf = gg.check_package(pkg2, {"layers": 2, "copper_oz": 1})
    record("GG17", "斜向圆形开窗用圆心距-半径和(0.15)，外接框近似会误报 0",
           abs(meas2.get("min_mask_bridge", 0) - 0.15) < 0.01,
           str(meas2.get("min_mask_bridge")))
    # 3) RoundRect / Rect 宏（真实板阻焊层大量使用）：必须解析出尺寸，不能当 0 尺寸点
    #    RoundRect 参数 = 线宽X$2X$3X$4X$5 → 外接 = 2*max(|对角|)+线宽
    hdr2 = "%FSLAX45Y45*%\n%MOMM*%\n"
    gko2 = (hdr2 + "%ADD10C,0.1*%\nG54D10*\nG01X0Y0D02*\nG01X2000000Y0D01*\n"
            "G01X2000000Y2000000D01*\nG01X0Y2000000D01*\nG01X0Y0D01*\nM02*\n")
    gts3 = (hdr2 + "%ADD10RoundRect,0.1016X-0.5X0.5X0.5X0.5*%\n%ADD11Rect,1.0X1.0X0*%\n"
            "G54D10*\nG01X500000Y1000000D03*\nG01X1500000Y1000000D03*\nM02*\n")
    gtl3 = hdr2 + "%ADD10C,0.5*%\nG54D10*\nG01X500000Y1000000D03*\nM02*\n"
    pkg3 = {k: v.encode() for k, v in {
        "Gerber_TopLayer.GTL": gtl3, "Gerber_BottomLayer.GBL": gtl3, "Gerber_BoardOutlineLayer.GKO": gko2,
        "Gerber_TopSolderMaskLayer.GTS": gts3, "Gerber_BottomSolderMaskLayer.GBS": gts3}.items()}
    _i, meas3, _n, _inf = gg.check_package(pkg3, {"layers": 2, "copper_oz": 1})
    # 两个 RoundRect 1.1016x1.1016，中心距 1.0 → bbox 重叠 → 0；若解析失败(0尺寸)则间距=1.0
    # 用中心距 2.0 更清楚：尺寸 1.1016，间距应为 2.0-1.1016=0.8984
    gts4 = (hdr2 + "%ADD10RoundRect,0.1016X-0.5X0.5X0.5X0.5*%\n"
            "G54D10*\nG01X500000Y1000000D03*\nG01X700000Y1000000D03*\nM02*\n")
    pkg4 = {k: v.encode() for k, v in {
        "Gerber_TopLayer.GTL": gtl3, "Gerber_BottomLayer.GBL": gtl3, "Gerber_BoardOutlineLayer.GKO": gko2,
        "Gerber_TopSolderMaskLayer.GTS": gts4, "Gerber_BottomSolderMaskLayer.GBS": gts4}.items()}
    _i, meas4, _n, _inf = gg.check_package(pkg4, {"layers": 2, "copper_oz": 1})
    record("GG18", "RoundRect 宏必须解析尺寸（1.1016 宽，中心距 2.0 → 间距 0.8984，而非按 0 尺寸算成 2.0）",
           abs(meas4.get("min_mask_bridge", 0) - 0.8984) < 0.02,
           str(meas4.get("min_mask_bridge")))


def test_uncovered_completeness():
    """数据自洽：规则库每个 key 必须归入 coverage 的 gerber/process/none 之一；
    且 UNCOVERED 必须由 coverage.none 生成（不在代码里手写清单）。"""
    d = sc.load_json(sc.DATA / "jlc-pcb-capabilities.json")
    allkeys = {r.get("key") for r in d.get("rules", [])}
    cov = d.get("coverage", {})
    none_items = cov.get("none", [])
    covered = set(cov.get("gerber", [])) | set(cov.get("process", [])) | {x["key"] for x in none_items}
    missing, extra = allkeys - covered, covered - allkeys
    record("GG19", "规则库每个 key 在 coverage 中有归属（无静默漏项、无多余项）",
           not missing and not extra, f"漏 {sorted(missing)} 多 {sorted(extra)}")
    expect = [f"{x['label']}({x['key']}，{x['reason']})" for x in none_items]
    record("GG20", "UNCOVERED 由 coverage.none 生成，与数据完全一致",
           list(gg.UNCOVERED) == expect, f"实际 {gg.UNCOVERED[:2]}… 期望 {expect[:2]}…")


def test_unknown_aperture_warn():
    """未识别的 aperture 宏必须显式告警：静默变成 0 尺寸点会让阻焊桥/丝印漏报（比误报危险）。"""
    hdr = "%FSLAX45Y45*%\n%MOMM*%\n"
    gko = (hdr + "%ADD10C,0.1*%\nG54D10*\nG01X0Y0D02*\nG01X2000000Y0D01*\n"
           "G01X2000000Y2000000D01*\nG01X0Y2000000D01*\nG01X0Y0D01*\nM02*\n")
    gtl = hdr + "%ADD10C,0.5*%\nG54D10*\nG01X500000Y1000000D03*\nM02*\n"
    # Polygon 是故意造的未识别宏；C,1.2 是可识别的对照
    gts = (hdr + "%ADD10Polygon,1.0X5*%\n%ADD11C,1.2*%\n"
           "G54D10*\nG01X500000Y1000000D03*\nG54D11*\nG01X1500000Y1000000D03*\nM02*\n")
    pkg = {k: v.encode() for k, v in {
        "Gerber_TopLayer.GTL": gtl, "Gerber_BottomLayer.GBL": gtl, "Gerber_BoardOutlineLayer.GKO": gko,
        "Gerber_TopSolderMaskLayer.GTS": gts, "Gerber_BottomSolderMaskLayer.GBS": gts}.items()}
    items, _m, _n, _inf = gg.check_package(pkg, {"layers": 2, "copper_oz": 1})
    hits = [i for i in items if i["id"] == "GB.APERTURE.UNKNOWN" and i["status"] == "WARN"]
    record("GG21", "未识别的 aperture 宏(Polygon) → GB.APERTURE.UNKNOWN WARN，不得静默当 0 尺寸",
           bool(hits) and "未识别" in hits[0]["msg"] and "Polygon" in hits[0]["msg"],
           str(hits[:1])[:160])


def test_fmt_and_outline_empty():
    """补齐两个此前无测试覆盖的检查项：格式一致性、空板框。"""
    h45, h26 = "%FSLAX45Y45*%\n%MOMM*%\n", "%FSLAX26Y26*%\n%MOMM*%\n"
    gko = (h45 + "%ADD10C,0.1*%\nG54D10*\nG01X0Y0D02*\nG01X2000000Y0D01*\n"
           "G01X2000000Y2000000D01*\nG01X0Y2000000D01*\nG01X0Y0D01*\nM02*\n")
    gtl = h45 + "%ADD10C,0.5*%\nG54D10*\nG01X500000Y1000000D03*\nM02*\n"
    gts = h45 + "%ADD10C,0.6*%\nG54D10*\nG01X500000Y1000000D03*\nM02*\n"
    gbl26 = h26 + "%ADD10C,0.5*%\nG54D10*\nG01X50000Y100000D03*\nM02*\n"
    pkg = {k: v.encode() for k, v in {
        "Gerber_TopLayer.GTL": gtl, "Gerber_BottomLayer.GBL": gbl26, "Gerber_BoardOutlineLayer.GKO": gko,
        "Gerber_TopSolderMaskLayer.GTS": gts, "Gerber_BottomSolderMaskLayer.GBS": gts}.items()}
    items, _m, _n, _i = gg.check_package(pkg, {"layers": 2, "copper_oz": 1})
    hit = [i for i in items if i["id"] == "GB.FMT.CONSIST" and i["status"] == "BLOCK"]
    record("GG22", "各层坐标格式不一致(2:6 vs 4:5) → GB.FMT.CONSIST BLOCK", bool(hit), str(hit[:1])[:120])
    gko_empty = h45 + "%ADD10C,0.1*%\nM02*\n"
    pkg2 = {k: v.encode() for k, v in {
        "Gerber_TopLayer.GTL": gtl, "Gerber_BottomLayer.GBL": gtl, "Gerber_BoardOutlineLayer.GKO": gko_empty,
        "Gerber_TopSolderMaskLayer.GTS": gts, "Gerber_BottomSolderMaskLayer.GBS": gts}.items()}
    items2, _m, _n, _i = gg.check_package(pkg2, {"layers": 2, "copper_oz": 1})
    hit2 = [i for i in items2 if i["id"] == "GB.OUTLINE.EMPTY" and i["status"] == "BLOCK"]
    record("GG23", "板框无任何线段 → GB.OUTLINE.EMPTY BLOCK", bool(hit2), str(hit2[:1])[:120])
    # 插件孔孔边间隙（与过孔同构）：两孔 1.0mm 孔径、中心距 3.0mm → 间隙 2.0mm
    h = "%FSLAX45Y45*%\n%MOMM*%\n"
    gko2 = (h + "%ADD10C,0.1*%\nG54D10*\nG01X0Y0D02*\nG01X1000000Y0D01*\n"
            "G01X1000000Y1000000D01*\nG01X0Y1000000D01*\nG01X0Y0D01*\nM02*\n")
    cu = h + "%ADD10C,1.5*%\nG54D10*\nG01X200000Y200000D03*\nG01X500000Y200000D03*\nM02*\n"
    drl = ("M48\n;TYPE=PLATED\nFMAT,2\nMETRIC\nT1C1.000\n%\nG90\nG05\nT1\n"
           "X2.0Y2.0\nX5.0Y2.0\nT0\nM30\n")
    pkg3 = {k: v.encode() for k, v in {
        "Gerber_TopLayer.GTL": cu, "Gerber_BottomLayer.GBL": cu, "Gerber_BoardOutlineLayer.GKO": gko2,
        "Gerber_TopSolderMaskLayer.GTS": cu, "Gerber_BottomSolderMaskLayer.GBS": cu,
        "Drill_PTH_Through.DRL": drl}.items()}
    _i3, m3, _n3, _l3 = gg.check_package(pkg3, {"layers": 2, "copper_oz": 1})
    record("GG24", "插件孔孔边间隙：孔径 1.0、中心距 3.0 → min_th_hole_gap 2.0",
           abs(m3.get("min_th_hole_gap", -1) - 2.0) < 0.05, str(m3.get("min_th_hole_gap")))
    # 包内缺 NPTH / 缺槽时必须明确说明（区分「包没有」与「算不出」）——
    # 曾因 dict 解包少一层，条件恒假，提示静默消失
    _i4, _m4, n4, _l4 = gg.check_package(pkg3, {"layers": 2, "copper_oz": 1})
    has_npth = any("NPTH" in x for x in n4)
    has_slot = any("槽" in x for x in n4)
    record("GG25", "缺 NPTH/槽 时给出明确说明（不是只说「缺实测值」）", has_npth and has_slot,
           f"npth={has_npth} slot={has_slot}")


# ───────────────────────── gerber_guard 加固 ─────────────────────────
def test_gerber_hardening():
    base = load(BASE)
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "p.json"
        p.write_text(json.dumps({"layers": 1, "copper_oz": 1, "thickness_mm": 1.6, "surface": "ENIG",
                                  "edge": "routed", "mask_color": "green"}), encoding="utf-8")
        c, o = run_guard(base, process=p)
        record("G22", "声明 layers=1 但包是 2 层 → 退出码 1 且报 GB.LAYERS.MATCH（单层声明也必须核对）",
               c == 1 and "GB.LAYERS.MATCH" in o, o[:300])
    with tempfile.TemporaryDirectory() as td:
        zp = Path(td) / "dup.zip"
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("a/Gerber_TopLayer.GTL", b"x")
            z.writestr("b/Gerber_TopLayer.GTL", b"y")
        c, o = _cap(gg.main, [str(zp)])
        record("G23", "zip 内同名不同目录的条目 → BLOCKED(2)（不得静默覆盖成一份）",
               c == 2 and "BLOCKED" in o, o[:220])


# ───────────────────────── bom_cpl_guard 加固 ─────────────────────────
def test_bomcpl_hardening():
    src = ("Designator,Mid X (mm),Mid Y (mm),Layer,Rotation\n"
           "R1,1.5MM,2.5MM,T,0\n"
           "R2,3,4,T,90\n")
    with tempfile.TemporaryDirectory() as td:
        s = Path(td) / "in.csv"
        s.write_text(src, encoding="utf-8")
        dst = Path(td) / "out.csv"
        bg.normalize(s, dst, "cpl")
        text = dst.read_text(encoding="utf-8")
        c, o = run_bc(None, text)
        record("K33", "表头带单位(Mid X (mm))经 normalize 后再 check → 不再报 CPL.HEADER.UNIT",
               "CPL.HEADER.UNIT" not in o, o[:250])
        record("K34", "数值带大写单位(1.5MM)经 normalize → mm 后缀被剥掉", "1.5MM" not in text and "1.5," in text, text[:160])
    bom = "Comment,Designator,Footprint\n10uF,R1,C0805\n"
    cpl = "Designator,Mid X,Mid Y,Layer,Rotation\nr1,1.0,2.0,T,0\n"
    with tempfile.TemporaryDirectory() as td:
        b = Path(td) / "b.csv"
        b.write_text(bom, encoding="utf-8")
        cp = Path(td) / "c.csv"
        cp.write_text(cpl, encoding="utf-8")
        c, o = run_bc(b.read_text(encoding="utf-8"), cp.read_text(encoding="utf-8"))
        record("K35", "BOM 位号 R1 与坐标位号 r1 交叉比较 → 不误报 X.BOM_CPL.SET",
               c == 0 and "【阻断级】" not in o, o[:250])
        b2 = Path(td) / "b2.csv"
        b2.write_text('Comment,Designator,Footprint\n10uF,"R1,r1",C0805\n', encoding="utf-8")
        c, o = run_bc(b2.read_text(encoding="utf-8"), None)
        record("K36", "文件内大小写冲突仍必须报：BOM.DES.CASE_DUP", c == 1 and "BOM.DES.CASE_DUP" in o, o[:220])
        cp2 = Path(td) / "c2.csv"
        cp2.write_text("Designator,Mid X,Mid Y,Layer,Rotation\nR1,1.0,2.0,T,0\nr1,3,4,T,0\n", encoding="utf-8")
        c, o = run_bc(None, cp2.read_text(encoding="utf-8"))
        record("K36b", "坐标文件内位号重复(含大小写)仍必须报：CPL.DES.DUP", c == 1 and "CPL.DES.DUP" in o, o[:220])
    # 坏 Gerber zip：board_from_gerber 直接调用 read_package，必须转成受控 BLOCKED，
    # 不得因 gerber_guard.Unsupported 与 bom_cpl_guard.Unsupported 是两个类而抛 traceback。
    with tempfile.TemporaryDirectory() as td:
        bad = Path(td) / "bad.zip"
        bad.write_text("not a zip", encoding="utf-8")
        b = Path(td) / "b.csv"
        b.write_text(bom, encoding="utf-8")
        cp = Path(td) / "c.csv"
        cp.write_text(cpl, encoding="utf-8")
        buf, err = io.StringIO(), io.StringIO()
        crashed = False
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
                code = bg.main(["check", "--bom", str(b), "--cpl", str(cp), "--gerber", str(bad)])
        except Exception:
            crashed, code = True, -1
        out = buf.getvalue() + err.getvalue()
        record("K37", "坏 Gerber zip 经 board_from_gerber → BLOCKED(2)，不抛 traceback",
               (not crashed) and code == 2 and "不是有效的 zip" in out, out[:220])


# ───────────────────────── CLI 通道加固 ─────────────────────────
class _FakeProc:
    def __init__(self, out, err=""):
        self.stdout, self.stderr, self.returncode = out, err, 0


class _FakeSub:
    def __init__(self, out):
        self._out = out

    def run(self, cmd, **kw):
        return _FakeProc(self._out)


def test_cli_hardening():
    # ok:true 但没有 value → 抛 BridgeError，不得把 None 当空结果
    old_find, old_run = cc.find_cli, cc._run_cli
    raised = False
    try:
        cc.find_cli = lambda: "fake-cli"
        cc._run_cli = lambda *a, **k: {"ok": True}
        cc.execute("return 1;", window_id="s1")
    except cc.BridgeError:
        raised = True
    finally:
        cc.find_cli, cc._run_cli = old_find, old_run
    record("C08", "CLI 信封 ok:true 但无 value → execute 抛 BridgeError（不得当成空结果继续）", raised)

    # 多行美化 JSON：整段解析（不再整条通道 BLOCKED）
    old_sub = cc.subprocess
    try:
        cc.subprocess = _FakeSub('{\n  "ok": true,\n  "value": {\n    "n": 1\n  }\n}\n')
        env = cc._run_cli("fake-cli", ["doctor"])
        ok9 = isinstance(env, dict) and env.get("ok") is True and env.get("value") == {"n": 1}
        cc.subprocess = _FakeSub('客户端日志行\n{"ok": true, "value": 2}\n')
        env2 = cc._run_cli("fake-cli", ["doctor"])
        ok10 = isinstance(env2, dict) and env2.get("value") == 2
    finally:
        cc.subprocess = old_sub
    record("C09", "CLI 输出多行美化 JSON → _run_cli 能解析（不再整条通道 BLOCKED）", ok9)
    record("C10", "CLI 输出夹带日志行时逐行回退仍能取到单行 JSON 信封", ok10)

    # discover() 返回 health dict：假 port 元组与顶层 bridgeVersion 不得出现在外层
    old_find, old_run = cc.find_cli, cc._run_cli
    try:
        cc.find_cli = lambda: "fake-cli"
        cc._run_cli = lambda *a, **k: {"ok": True, "value": {"connected": True, "versionMatch": True,
                                                             "port": 1234, "bridgeVersion": "0.9"}}
        h = cc.discover()
    finally:
        cc.find_cli, cc._run_cli = old_find, old_run
    record("C11", "discover() 返回 health dict：外层无假 port/bridgeVersion，原始 doctor 输出在 doctor 里",
           isinstance(h, dict) and "port" not in h and "bridgeVersion" not in h
           and h.get("doctor", {}).get("port") == 1234 and h.get("service") == "lceda-cli"
           and h.get("edaConnected") is True and h.get("versionMatch") is True, str(h)[:200])

    # health 子命令：versionMatch=false → stderr 警告
    old_disc, old_pick = cc.discover, cc._pick_session
    try:
        cc.discover = lambda: {"service": "lceda-cli", "edaConnected": True, "versionMatch": False,
                                "cli": "fake-cli", "doctor": {}}
        cc._pick_session = lambda cli: "sid-1"
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = cc.main(["health"])
    finally:
        cc.discover, cc._pick_session = old_disc, old_pick
    record("C12", "health：versionMatch=false 时 stderr 给出警告", code == 0 and "versionMatch" in err.getvalue(),
           err.getvalue()[:200])


# ───────────────────────── DRC 取数失败不得当成零错误 ─────────────────────────
def test_drc_hardening():
    import drc_check as dc
    record("DC01", "DRC 的 JS 源码保留 drcErr 与 Array.isArray 守卫（取数失败不得当成零错误）",
           "drcErr" in dc.JS and "Array.isArray(r)" in dc.JS, dc.JS[:200])
    old_exec = dc.bc.execute
    try:
        dc.bc.execute = lambda *a, **k: {"docType": 3, "drcErr": "pcb_Drc.check 未返回数组"}
        c2, o2 = _cap(dc.main, [])
        dc.bc.execute = lambda *a, **k: ["not", "a", "dict"]
        c3, o3 = _cap(dc.main, [])
    finally:
        dc.bc.execute = old_exec
    record("DC02", "pcb_Drc.check 返回非数组 → drcErr → BLOCKED(2)，不得判成无错误", c2 == 2 and "BLOCKED" in o2, o2[:200])
    record("DC03", "DRC 返回值不是对象 → BLOCKED(2)，不得判成无错误", c3 == 2 and "BLOCKED" in o3, o3[:200])


# ───────────────────────── 导出脚本加固 ─────────────────────────
def test_export_hardening():
    import export_bom_cpl as eb
    import export_gerber as eg
    old_exec = eg.bc.execute
    try:
        eg.bc.execute = lambda *a, **k: ["not", "a", "dict"]
        with tempfile.TemporaryDirectory() as td:
            c, o = _cap(eg.main, ["--out", str(Path(td) / "x.zip")])
    finally:
        eg.bc.execute = old_exec
    record("EG01", "export_gerber 返回值不是对象 → BLOCKED(2)", c == 2, o[:200])

    old_exec = eb.bc.execute
    try:
        eb.bc.execute = lambda *a, **k: {"docType": 3, "bom": {"size": 0, "b64": ""}, "cpl": {"size": 0, "b64": ""}}
        with tempfile.TemporaryDirectory() as td:
            c, o = _cap(eb.main, ["--out-dir", td, "--prefix", "T"])
            left = sorted(p.name for p in Path(td).iterdir())
    finally:
        eb.bc.execute = old_exec
    record("EB01", "export_bom_cpl 规范化阶段失败 → 退出码 2 并清理本次写出的文件（不留半成品）",
           c == 2 and not left, f"code={c} left={left}")


# ───────────────────────── PCB 机械孔白名单与零 90° 直角布线守卫 ─────────────────────────
def test_pcb_routing_guard():
    import pcb_routing_guard as prg

    def run_prg(args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = prg.main(args)
        return code, out.getvalue() + err.getvalue()

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        # 1) 45° 倒角布线 → 0 直角，退出 0
        f45 = td / "r45.json"
        f45.write_text(json.dumps({
            "tracks": [
                {"id": "t1", "net": "SDA", "layer": 1, "x1": 0, "y1": 0, "x2": 80, "y2": 0},
                {"id": "t2", "net": "SDA", "layer": 1, "x1": 80, "y1": 0, "x2": 100, "y2": 20},
                {"id": "t3", "net": "SDA", "layer": 1, "x1": 100, "y1": 20, "x2": 100, "y2": 100},
            ]
        }), encoding="utf-8")
        c, o = run_prg(["check-routing", "--input", str(f45)])
        record("PG01", "45° 倒角布线 → 零 90° 直角，退出 0", c == 0 and "零 90°" in o, o[:160])

        # 2) 同网同层 90° L 拐点 → 检出并退出 1
        f90 = td / "r90.json"
        f90.write_text(json.dumps({
            "tracks": [
                {"id": "t1", "net": "SCL", "layer": 1, "x1": 0, "y1": 0, "x2": 100, "y2": 0},
                {"id": "t2", "net": "SCL", "layer": 1, "x1": 100, "y1": 0, "x2": 100, "y2": 100},
            ]
        }), encoding="utf-8")
        c, o = run_prg(["check-routing", "--input", str(f90)])
        record("PG02", "同网络同层 90° L 形拐点 → BLOCK(1)", c == 1 and "SCL" in o and "90.0°" in o, o[:160])

        # 3) Polyline 折线内的 90° 拐点（含 EDA raw_polygon）→ 检出并退出 1
        fpl = td / "rpl.json"
        fpl.write_text(json.dumps({
            "polylines": [
                {"id": "p1", "net": "VCC", "layer": 2, "raw_polygon": [0, 0, "L", 50, 0, "L", 50, 50]}
            ]
        }), encoding="utf-8")
        c, o = run_prg(["check-routing", "--input", str(fpl)])
        record("PG03", "Polyline(raw_polygon) 内 90° 拐点 → BLOCK(1)", c == 1 and "VCC" in o, o[:160])

        # 4) 不同层或不同网络在同坐标成 90° → 不误报
        fdiff = td / "rdiff.json"
        fdiff.write_text(json.dumps({
            "tracks": [
                {"id": "a", "net": "N1", "layer": 1, "x1": 0, "y1": 0, "x2": 100, "y2": 0},
                {"id": "b", "net": "N1", "layer": 2, "x1": 100, "y1": 0, "x2": 100, "y2": 100},
                {"id": "c", "net": "N2", "layer": 1, "x1": 100, "y1": 0, "x2": 100, "y2": 100},
            ]
        }), encoding="utf-8")
        c, o = run_prg(["check-routing", "--input", str(fdiff)])
        record("PG04", "跨层/异网 90° 交汇 → 不误报直角(0)", c == 0, o[:160])

        # 5) 规范 T 接（度=3）与焊盘中心引出 → 不误报为 L 形直角
        ftj = td / "rtj.json"
        ftj.write_text(json.dumps({
            "tracks": [
                {"id": "t1", "net": "GND", "layer": 1, "x1": 0, "y1": 0, "x2": 100, "y2": 0},
                {"id": "t2", "net": "GND", "layer": 1, "x1": 100, "y1": 0, "x2": 200, "y2": 0},
                {"id": "t3", "net": "GND", "layer": 1, "x1": 100, "y1": 0, "x2": 100, "y2": 80},
                {"id": "p1", "net": "SIG", "layer": 1, "x1": 300, "y1": 0, "x2": 350, "y2": 0},
                {"id": "p2", "net": "SIG", "layer": 1, "x1": 350, "y1": 0, "x2": 350, "y2": 50},
            ],
            "pad_centers": [{"x": 350, "y": 0, "layer": 1}]
        }), encoding="utf-8")
        c, o = run_prg(["check-routing", "--input", str(ftj)])
        record("PG05", "T 接(度=3) 与焊盘中心双向引出 → 不误报 L 直角(0)", c == 0, o[:160])

        # 6) 机械孔白名单快照 + 无变化对账 → PASS(0)
        raw_holes = {
            "holes": [
                {"id": "M3_L", "kind": "via", "net": "", "x": 688.976, "y": -590.561, "hole_dia_mm": 3.2, "locked": True},
                {"id": "M3_R", "kind": "via", "net": "", "x": 1476.378, "y": -590.561, "hole_dia_mm": 3.2, "locked": True},
                {"id": "v_gnd", "kind": "via", "net": "GND", "x": 100.0, "y": 100.0, "hole_dia_mm": 0.3, "locked": False},
            ]
        }
        fh_raw = td / "holes_raw.json"
        fh_base = td / "holes_base.json"
        fh_raw.write_text(json.dumps(raw_holes), encoding="utf-8")
        c1, o1 = run_prg(["snapshot", "--input", str(fh_raw), "--out", str(fh_base)])
        snap = json.loads(fh_base.read_text(encoding="utf-8")) if fh_base.exists() else {}
        c2, o2 = run_prg(["verify-holes", "--baseline", str(fh_base), "--current", str(fh_raw)])
        record("PG06", "机械孔白名单：只冻结 2 个 M3 孔(忽略普通信号过孔)且对账 PASS",
               c1 == 0 and snap.get("hole_count") == 2 and c2 == 0, f"{o1} | {o2}")

        # 7) 模拟 clearRouting() 误删一枚定位孔 → BLOCK(1)
        fh_miss = td / "holes_miss.json"
        fh_miss.write_text(json.dumps({"holes": [raw_holes["holes"][0], raw_holes["holes"][2]]}), encoding="utf-8")
        c, o = run_prg(["verify-holes", "--baseline", str(fh_base), "--current", str(fh_miss)])
        record("PG07", "定位孔被清线误删 → PCB.MECH.HOLE_MISSING BLOCK(1)",
               c == 1 and "PCB.MECH.HOLE_MISSING" in o, o[:160])

        # 8) 定位孔位置偏移超差或孔径被改 → BLOCK(1)
        fh_shift = td / "holes_shift.json"
        h_shifted = [dict(raw_holes["holes"][0], x=700.0), dict(raw_holes["holes"][1], hole_dia_mm=2.5)]
        fh_shift.write_text(json.dumps({"holes": h_shifted}), encoding="utf-8")
        c, o = run_prg(["verify-holes", "--baseline", str(fh_base), "--current", str(fh_shift)])
        record("PG08", "定位孔偏移或孔径改变 → BLOCK(1)",
               c == 1 and "PCB.MECH.HOLE_MISSING" in o and "PCB.MECH.HOLE_RESIZED" in o, o[:200])

        # 9) 原锁定定位孔被意外解锁 → BLOCK(1)
        fh_unlk = td / "holes_unlock.json"
        fh_unlk.write_text(json.dumps({
            "holes": [dict(raw_holes["holes"][0], locked=False), raw_holes["holes"][1]]
        }), encoding="utf-8")
        c, o = run_prg(["verify-holes", "--baseline", str(fh_base), "--current", str(fh_unlk)])
        record("PG09", "原锁定定位孔被解锁 → PCB.MECH.HOLE_UNLOCKED BLOCK(1)",
               c == 1 and "PCB.MECH.HOLE_UNLOCKED" in o, o[:160])

        # 10) 空走线输入 / 快照拒绝覆盖 → BLOCKED(2)
        fempty = td / "empty.json"
        fempty.write_text(json.dumps({"tracks": [], "polylines": []}), encoding="utf-8")
        c1, o1 = run_prg(["check-routing", "--input", str(fempty)])
        c2, o2 = run_prg(["snapshot", "--input", str(fh_raw), "--out", str(fh_base)])
        record("PG10", "空走线输入与快照覆盖保护 → BLOCKED(2)",
               c1 == 2 and c2 == 2 and "拒绝覆盖" in o2, f"{o1[:80]} | {o2[:80]}")

        # 12) 45° 锐角酸蚀陷阱（内角 45° < 80°）→ PCB.ROUTE.ACUTE_ANGLE BLOCK(1)
        facute = td / "racute.json"
        facute.write_text(json.dumps({
            "tracks": [
                {"id": "a1", "net": "SW", "layer": 1, "x1": 0, "y1": 0, "x2": 100, "y2": 0},
                {"id": "a2", "net": "SW", "layer": 1, "x1": 100, "y1": 0, "x2": 50, "y2": 50},
            ]
        }), encoding="utf-8")
        c, o = run_prg(["check-routing", "--input", str(facute)])
        record("PG12", "锐角蚀刻陷阱(内角 45° < 80°) → PCB.ROUTE.ACUTE_ANGLE BLOCK(1)",
               c == 1 and "PCB.ROUTE.ACUTE_ANGLE" in o and "45.0°" in o, o[:160])

        # 13) 135° 标准 45° 折角 + 180° 共线续接 → PASS(0)
        fok = td / "rok.json"
        fok.write_text(json.dumps({
            "tracks": [
                {"id": "s1", "net": "D+", "layer": 1, "x1": 0, "y1": 0, "x2": 50, "y2": 0},
                {"id": "s2", "net": "D+", "layer": 1, "x1": 50, "y1": 0, "x2": 100, "y2": 0},
                {"id": "s3", "net": "D+", "layer": 1, "x1": 100, "y1": 0, "x2": 140, "y2": 40},
            ]
        }), encoding="utf-8")
        c, o = run_prg(["check-routing", "--input", str(fok)])
        record("PG13", "135° 标准倒角与 180° 共线续接 → 零锐角/零直角 PASS(0)",
               c == 0 and "零锐角" in o, o[:160])

        # 14) 块级布局距离约束：near & apart 全满足 → PASS(0)
        fcomp = td / "comps.json"
        fcomp.write_text(json.dumps({
            "unit": "mm",
            "components": [
                {"ref": "U1", "x": 10.0, "y": 10.0},
                {"ref": "C1", "x": 12.0, "y": 10.0},
                {"ref": "U9", "x": 45.0, "y": 10.0},
                {"ref": "L1", "x": 20.0, "y": 10.0},
            ]
        }), encoding="utf-8")
        frules_ok = td / "prules_ok.json"
        frules_ok.write_text(json.dumps({
            "rules": [
                {"id": "DECAP", "type": "near", "ref_a": "C1", "ref_b": "U1", "max_mm": 3.0},
                {"id": "MAG_SEP", "type": "apart", "ref_a": "U9", "ref_b": "L1", "min_mm": 20.0},
            ]
        }), encoding="utf-8")
        c, o = run_prg(["check-placement", "--rules", str(frules_ok), "--input", str(fcomp)])
        record("PG14", "块级布局约束(near<=3mm & apart>=20mm)全满足 → PASS(0)", c == 0 and "通过" in o, o[:160])

        # 15) 块级布局距离违例(去耦过远 + 敏感器件过近) → BLOCK(1)
        frules_bad = td / "prules_bad.json"
        frules_bad.write_text(json.dumps({
            "rules": [
                {"id": "DECAP_FAR", "type": "near", "ref_a": "C1", "ref_b": "U1", "max_mm": 1.0},
                {"id": "MAG_CLOSE", "type": "apart", "ref_a": "U9", "ref_b": "L1", "min_mm": 30.0},
            ]
        }), encoding="utf-8")
        c, o = run_prg(["check-placement", "--rules", str(frules_bad), "--input", str(fcomp)])
        record("PG15", "块级布局违例 → PCB.PLACE.TOO_FAR 与 PCB.PLACE.TOO_CLOSE BLOCK(1)",
               c == 1 and "PCB.PLACE.TOO_FAR" in o and "PCB.PLACE.TOO_CLOSE" in o, o[:200])

        # 16) 后布线电源线宽语义审计：全满足 → PASS(0)
        fpow_r = td / "pow_tracks.json"
        fpow_r.write_text(json.dumps({
            "tracks": [
                {"id": "p1", "net": "12V_IN", "layer": 1, "width_mm": 0.6, "x1": 0, "y1": 0, "x2": 100, "y2": 0},
                {"id": "p2", "net": "5V", "layer": 1, "width_mil": 20.0, "x1": 0, "y1": 20, "x2": 100, "y2": 20},
            ]
        }), encoding="utf-8")
        fpow_spec = td / "pow_spec.json"
        fpow_spec.write_text(json.dumps({
            "nets": [
                {"net": "12V_IN", "min_width_mm": 0.5},
                {"net": "5V", "min_width_mm": 0.4},
            ]
        }), encoding="utf-8")
        c, o = run_prg(["check-power-widths", "--rules", str(fpow_spec), "--input", str(fpow_r)])
        record("PG16", "电源网络线宽语义审计全满足 → PASS(0)", c == 0 and "PASS" in o, o[:160])

        # 17) 电源线误画成细信号线(0.15mm < 0.5mm) + 声明网络未布线 → BLOCK(1)
        fpow_bad = td / "pow_bad.json"
        fpow_bad.write_text(json.dumps({
            "tracks": [
                {"id": "thin1", "net": "12V_IN", "layer": 1, "width_mm": 0.15, "x1": 0, "y1": 0, "x2": 100, "y2": 0},
            ]
        }), encoding="utf-8")
        c, o = run_prg(["check-power-widths", "--rules", str(fpow_spec), "--input", str(fpow_bad)])
        record("PG17", "细电源线与未布线电源网 → PCB.POWER.TRACE_TOO_THIN & NET_UNROUTED BLOCK(1)",
               c == 1 and "PCB.POWER.TRACE_TOO_THIN" in o and "PCB.POWER.NET_UNROUTED" in o, o[:200])

        # 18) assets/ 交接模板与 pcb_routing_guard 契约严格一致（防模板与脚本漂移）
        tpl_place = json.loads((ROOT / "assets" / "placement-rules.template.json").read_text(encoding="utf-8"))
        tpl_power = json.loads((ROOT / "assets" / "power-widths.template.json").read_text(encoding="utf-8"))
        sample_comps = {"unit": "mm", "components": [
            {"ref": "U1", "x": 10.0, "y": 10.0}, {"ref": "C1", "x": 11.5, "y": 10.0},
            {"ref": "J1", "x": 0.0, "y": 10.0}, {"ref": "D1", "x": 4.0, "y": 10.0},
            {"ref": "L1", "x": 20.0, "y": 10.0}, {"ref": "U2", "x": 40.0, "y": 10.0},
        ]}
        sample_tracks = {
            "tracks": [
                {"id": "t1", "net": "VIN", "layer": 1, "width_mm": 0.6, "x1": 0, "y1": 0, "x2": 50, "y2": 0},
                {"id": "t2", "net": "3V3", "layer": 1, "width_mm": 0.4, "x1": 0, "y1": 20, "x2": 50, "y2": 20},
            ],
            "via_centers": [
                {"net": "VIN", "x": 10, "y": 0},
                {"net": "VIN", "x": 40, "y": 0},
            ],
        }
        tpl_place_live = {k: v for k, v in tpl_place.items() if k != "_example_only"}
        tpl_place_live["rules"] = [{k: v for k, v in r.items() if k != "metric"} for r in tpl_place["rules"]]
        tpl_power_live = {k: v for k, v in tpl_power.items() if k != "_example_only"}
        r_pl = prg.check_placement_constraints(sample_comps, tpl_place_live)
        r_pw = prg.check_power_widths(sample_tracks, tpl_power_live, prg.load_routing_rules())
        record("PG18", "assets/ 交接模板(移除 _example_only 后)可直接被守卫脚本解析通过",
               r_pl["overall"] == "PASS" and r_pw["overall"] == "PASS", f"{r_pl} | {r_pw}")

        # 20) 电源网络换层过孔瓶颈：min_vias=3 但只有 1 颗过孔 → PCB.POWER.VIA_TOO_FEW BLOCK(1)
        fpow_via_spec = td / "pow_via_spec.json"
        fpow_via_spec.write_text(json.dumps({"nets": [{"net": "12V_IN", "min_width_mm": 0.5, "min_vias": 3}]}), encoding="utf-8")
        fpow_via_bad = td / "pow_via_bad.json"
        fpow_via_bad.write_text(json.dumps({
            "tracks": [{"id": "p1", "net": "12V_IN", "layer": 1, "width_mm": 0.8, "x1": 0, "y1": 0, "x2": 100, "y2": 0}],
            "via_centers": [{"net": "12V_IN", "x": 50, "y": 0}],
        }), encoding="utf-8")
        fpow_via_ok = td / "pow_via_ok.json"
        fpow_via_ok.write_text(json.dumps({
            "tracks": [{"id": "p1", "net": "12V_IN", "layer": 1, "width_mm": 0.8, "x1": 0, "y1": 0, "x2": 100, "y2": 0}],
            "via_centers": [{"net": "12V_IN", "x": 40, "y": 0}, {"net": "12V_IN", "x": 50, "y": 0}, {"net": "12V_IN", "x": 60, "y": 0}],
        }), encoding="utf-8")
        c1, o1 = run_prg(["check-power-widths", "--rules", str(fpow_via_spec), "--input", str(fpow_via_bad)])
        c2, o2 = run_prg(["check-power-widths", "--rules", str(fpow_via_spec), "--input", str(fpow_via_ok)])
        record("PG20", "电源网换层过孔不足(1<3) → PCB.POWER.VIA_TOO_FEW BLOCK(1)；足额(3>=3) → PASS(0)",
               c1 == 1 and "PCB.POWER.VIA_TOO_FEW" in o1 and c2 == 0, f"{o1[:120]} | {o2[:80]}")

        # 19) 过孔中心(via_centers)处 90° 引出不误报为无焊盘直角，但锐角(<80°)仍报 BLOCK
        fvia = td / "rvia.json"
        fvia.write_text(json.dumps({
            "tracks": [
                {"id": "v1", "net": "SCL", "layer": 1, "x1": 0, "y1": 0, "x2": 100, "y2": 0},
                {"id": "v2", "net": "SCL", "layer": 1, "x1": 100, "y1": 0, "x2": 100, "y2": 100},
            ],
            "via_centers": [{"x": 100, "y": 0}]
        }), encoding="utf-8")
        c, o = run_prg(["check-routing", "--input", str(fvia)])
        record("PG19", "圆形过孔中心(via_centers)处 90° 引出不误报 L 形直角 → PASS(0)",
               c == 0 and "零锐角" in o, o[:160])

    # 11) 踩坑库完整性：4.1.128 实战坑 SC-01~04 / PC-01~03 均已入库且带 evidence
    pit = json.loads((ROOT / "data" / "known-pitfalls.json").read_text(encoding="utf-8"))
    by_id = {p["id"]: p for p in pit.get("pitfalls", [])}
    want_ids = ("SC-01", "SC-02", "SC-03", "SC-04", "PC-01", "PC-02", "PC-03")
    ok_pit = all(pid in by_id and bool(by_id[pid].get("evidence")) and bool(by_id[pid].get("countermeasure"))
                 for pid in want_ids)
    record("PG11", "known-pitfalls.json 含 SC-01~04 与 PC-01~03 且均有 evidence",
           ok_pit, str([pid for pid in want_ids if pid not in by_id]))


# ───────────────────────── 确定性硬件工程计算器 hw_calc ─────────────────────────
def test_hw_calc():
    import hw_calc as hc

    def run_hc(args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = hc.main(args)
        txt = out.getvalue().strip()
        return code, (json.loads(txt) if txt.startswith("{") else {}), err.getvalue()

    c, d, _ = run_hc(["trace-width", "--current", "2.0", "--temp-rise", "10", "--copper-oz", "1", "--layer", "external"])
    c_in, d_in, _ = run_hc(["trace-width", "--current", "2.0", "--temp-rise", "10", "--copper-oz", "1", "--layer", "internal"])
    record("HC01", "IPC-2221 载流线宽：外层 2A/10°C/1oz ≈ 0.78mm 且内层显著宽于外层",
           c == 0 and c_in == 0 and 0.70 < d.get("width_mm", 0) < 0.85 and d_in.get("width_mm", 0) > d.get("width_mm", 0) * 2,
           f"ext={d.get('width_mm')} int={d_in.get('width_mm')}")

    c, d, _ = run_hc(["ldo-thermal", "--vin", "5", "--vout", "3.3", "--iload", "0.1", "--rja", "100", "--tamb", "50"])
    record("HC02", "LDO 热耗裕量充足(Tj=67°C, margin=58°C) → PASS(0)",
           c == 0 and d.get("status") == "PASS" and abs(d.get("tj_c", 0) - 67.0) < 0.1, str(d))

    c, d, _ = run_hc(["ldo-thermal", "--vin", "24", "--vout", "3.3", "--iload", "0.1", "--rja", "60", "--tamb", "50"])
    record("HC03", "LDO 结温爆表(Tj=174.2°C > 125°C) → BLOCK(1)",
           c == 1 and d.get("status") == "BLOCK" and d.get("tj_c", 0) > 125.0, str(d))

    c1, d1, _ = run_hc(["divider", "--vin", "5", "--r-top", "1000", "--r-bot", "1800"])
    c2, d2, _ = run_hc(["divider", "--target-vout", "5.0", "--vref", "0.6", "--r-bot", "10000"])
    record("HC04", "电阻分压正算(5V*1.8/2.8≈3.214V)与反算上电阻(73.33kΩ)",
           c1 == 0 and abs(d1.get("vout_v", 0) - 3.21429) < 0.001 and c2 == 0 and abs(d2.get("r_top_ohm", 0) - 73333.33) < 1.0,
           f"{d1} | {d2}")

    c, d, _ = run_hc(["buck-inductor", "--vin-max", "15", "--vout", "5", "--iout", "1.0", "--fsw-khz", "500"])
    record("HC05", "Buck 电感计算(15V→5V/1A/500kHz → L≈22.2uH, Isat_min≈1.50A)",
           c == 0 and 21.0 < d.get("inductance_uh", 0) < 23.5 and d.get("recommended_isat_min_a", 0) > d.get("i_peak_a", 0),
           str(d))

    c, d, _ = run_hc(["rc-filter", "--r-ohm", "1000", "--c-nf", "100"])
    record("HC06", "RC 滤波(1kΩ+100nF → fc≈1591.5Hz, τ=100us)",
           c == 0 and abs(d.get("fc_hz", 0) - 1591.549) < 1.0 and abs(d.get("tau_us", 0) - 100.0) < 0.1, str(d))

    c1, d1, _ = run_hc(["esd-backfeed", "--v-high", "5.0", "--v-low", "3.3", "--r-series", "1000"])
    c2, d2, _ = run_hc(["esd-backfeed", "--v-high", "5.0", "--v-low", "3.3", "--r-series", "10000"])
    record("HC07", "ESD 倒灌电流：1k 串阻(1.4mA > 1mA) → BLOCK(1)；10k(0.14mA) → PASS(0)",
           c1 == 1 and d1.get("status") == "BLOCK" and c2 == 0 and d2.get("status") == "PASS", f"{d1} | {d2}")

    c1, d1, _ = run_hc(["tvs-chain", "--vin-max", "15", "--vrwm", "15.5", "--vbr-min", "16.7", "--vc-max", "24.4", "--ic-abs-max", "28"])
    c2, d2, _ = run_hc(["tvs-chain", "--vin-max", "15", "--vrwm", "12.0", "--vbr-min", "13.3", "--vc-max", "24.4", "--ic-abs-max", "20"])
    record("HC08", "TVS 钳位链不等式：合法链 PASS(0)，倒挂链(Vrwm<Vin_max 且 Vc>IC_abs) → BLOCK(1)",
           c1 == 0 and d1.get("status") == "PASS" and c2 == 1 and len(d2.get("violations", [])) == 2, f"{d1} | {d2}")

    c1, d1, _ = run_hc(["crystal-cl", "--c1-pf", "18", "--c2-pf", "18", "--c-stray-pf", "3"])
    c2, d2, _ = run_hc(["crystal-cl", "--target-cl-pf", "12", "--c-stray-pf", "4"])
    c3, d3, _ = run_hc(["via-current", "--current", "2.0"])
    record("HC09", "晶振负载电容互算(18pF→12pF / 目标12pF→16pF) 与过孔并联估算(2A→5孔)",
           c1 == 0 and abs(d1.get("effective_cl_pf", 0) - 12.0) < 0.01
           and c2 == 0 and abs(d2.get("c1_c2_each_pf", 0) - 16.0) < 0.01
           and c3 == 0 and d3.get("recommended_min_vias") == 5, f"{d1} | {d2} | {d3}")

    c, _d, err = run_hc(["buck-inductor", "--vin-max", "3.3", "--vout", "5", "--iout", "1", "--fsw-khz", "500"])
    record("HC10", "非法物理输入(Buck Vin<=Vout) → BLOCKED(2)", c == 2 and "BLOCKED" in err, err[:120])

    c1, _, e1 = run_hc(["buck-inductor", "--vin-max", "15", "--vout", "5", "--iout", "1", "--fsw-khz", "500", "--ripple-ratio", "2.5"])
    c2, _, e2 = run_hc(["divider", "--vin", "5", "--r-top", "1000", "--r-bot", "1000", "--target-vout", "3.3", "--vref", "0.6"])
    c3, _, e3 = run_hc(["crystal-cl", "--c1-pf", "18", "--c2-pf", "18", "--target-cl-pf", "12"])
    record("HC11", "DCM ripple_ratio>=2 与 divider/crystal 正反算参数混用 → BLOCKED(2)",
           c1 == 2 and c2 == 2 and c3 == 2, f"{e1[:50]} | {e2[:50]} | {e3[:50]}")

    c, d, _ = run_hc(["trace-width", "--current", "1.0", "--temp-rise", "10", "--copper-oz", "1", "--length-mm", "120", "--max-drop-v", "0.05"])
    record("HC12", "长线压降(1A/120mm/ΔV<=50mV)触发 IR Drop 限宽 > 温升限宽",
           c == 0 and d.get("limiting_factor") == "ir_drop" and d.get("recommended_width_mm", 0) > d.get("width_mm", 0) * 3,
           str(d))

    c1, d1, _ = run_hc(["i2c-pullup", "--vdd", "3.3", "--cb-pf", "100", "--mode", "fast"])
    c2, d2, _ = run_hc(["i2c-pullup", "--vdd", "3.3", "--cb-pf", "500", "--mode", "fast"])
    record("HC13", "I2C 上拉区间：100pF/400kHz 可行 PASS(0)；500pF/400kHz 不可行(Rp_min>Rp_max) BLOCK(1)",
           c1 == 0 and d1.get("feasible") is True and 900 < d1.get("rp_min_ohm", 0) < 1050 and 3400 < d1.get("rp_max_ohm", 0) < 3700
           and c2 == 1 and d2.get("feasible") is False, f"{d1} | {d2}")

    c1, d1, _ = run_hc(["trace-width", "--current", "1.0", "--temp-rise", "10", "--copper-oz", "1", "--length-mm", "50", "--max-drop-v", "0.05"])
    c2, d2, _ = run_hc(["trace-width", "--current", "1.0", "--temp-rise", "10", "--copper-oz", "1", "--length-mm", "50", "--round-trip", "--max-drop-v", "0.05"])
    record("HC14", "往返双程压降(--round-trip)：电阻与压降为单程 2 倍且推荐线宽翻倍",
           c1 == 0 and c2 == 0 and abs(d2.get("voltage_drop_v", 0) - 2 * d1.get("voltage_drop_v", 0)) < 0.001
           and abs(d2.get("width_for_ir_drop_mm", 0) - 2 * d1.get("width_for_ir_drop_mm", 0)) < 0.002, f"{d1} | {d2}")

    cb_ok, db_ok, _ = run_hc(["fanout-gap", "--kind", "bend", "--x", "0.50", "--y", "0.207", "--width", "0.254", "--gap", "0.15"])
    cb_bad, db_bad, _ = run_hc(["fanout-gap", "--kind", "bend", "--x", "0.50", "--y", "0.0", "--width", "0.254", "--gap", "0.15"])
    cv_ok, dv_ok, _ = run_hc(["fanout-gap", "--kind", "via", "--x", "0.50", "--y", "0.45", "--width", "0.508", "--gap", "0.16"])
    cl_bad, dl_bad, _ = run_hc(["fanout-gap", "--kind", "lane", "--x", "0.50", "--y", "0.25", "--width", "0.508", "--gap", "0.16"])
    record("HC15", "密脚扇出几何(bend/via/lane)：错位45°与交错过孔 PASS(0)，未错位与线穿近孔 BLOCK(1)",
           cb_ok == 0 and cb_bad == 1 and cv_ok == 0 and cl_bad == 1 and abs(dl_bad.get("actual_gap_mm", 0) - 0.121) < 0.001,
           f"{db_ok} | {db_bad} | {dv_ok} | {dl_bad}")


# ───────────────────────── 芯片特性卡守卫 chip_guard ─────────────────────────
def test_chip_guard():
    import chip_guard as cg
    import pcb_routing_guard as prg

    def run_cg(args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cg.main(args)
        return code, out.getvalue() + err.getvalue()

    tpl_path = ROOT / "assets" / "chip-card.template.json"
    tpl_data = json.loads(tpl_path.read_text(encoding="utf-8"))

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        p_hasl = td / "proc_hasl.json"
        p_hasl.write_text(json.dumps({"layers": 2, "copper_oz": 1, "surface": "HASL_LEADFREE"}), encoding="utf-8")
        p_enig = td / "proc_enig.json"
        p_enig.write_text(json.dumps({"layers": 2, "copper_oz": 1, "surface": "ENIG"}), encoding="utf-8")
        p_null = td / "proc_null.json"
        p_null.write_text(json.dumps({"layers": 2, "copper_oz": 1, "surface": None}), encoding="utf-8")

        # 1) 模板 + HASL 工艺 → 无阻断(0) 且输出峰值电流/无铜窗/非磁性紧固件提醒
        c, o = run_cg(["check", "--chips", str(tpl_path), "--process", str(p_hasl)])
        record("CG01", "芯片卡模板 + HASL 工艺 → PASS/WARN(0) 且检出峰值脉冲电流与非磁性提醒",
               c == 0 and "CHIP.POWER.PEAK_TRANSIENT" in o and "non_magnetic_fasteners" in o, o[:220])

        # 2) 磁敏禁 ENIG 但 process.json 选了 ENIG → BLOCK(1)
        c, o = run_cg(["check", "--chips", str(tpl_path), "--process", str(p_enig)])
        record("CG02", "磁敏芯片禁 ENIG 与 process.surface=ENIG 冲突 → CHIP.PROC.SURFACE_FORBIDDEN BLOCK(1)",
               c == 1 and "CHIP.PROC.SURFACE_FORBIDDEN" in o, o[:220])

        # 3) 芯片有表面处理禁令但 process.surface=null → Fail-Closed NEEDS_EVIDENCE(2)
        c, o = run_cg(["check", "--chips", str(tpl_path), "--process", str(p_null)])
        record("CG03", "芯片禁特定表面处理但工艺未声明 surface → NEEDS_EVIDENCE(2)",
               c == 2 and "CHIP.PROC.SURFACE_UNKNOWN" in o, o[:220])

        # 4) 同总线 I2C 7-bit 撞址（大小写/十进制归一化）→ BLOCK(1)；不同总线不误报
        c_col = td / "i2c_col.json"
        chips_col = json.loads(json.dumps(tpl_data))
        chips_col["chips"][0]["i2c"] = {"bus": "I2C1", "addr_7bit": 44}  # 44 == 0x2C
        c_col.write_text(json.dumps(chips_col), encoding="utf-8")
        c1, o1 = run_cg(["check", "--chips", str(c_col), "--process", str(p_hasl)])
        chips_col["chips"][0]["i2c"] = {"bus": "I2C2", "addr_7bit": "0x2c"}
        c_col.write_text(json.dumps(chips_col), encoding="utf-8")
        c2, o2 = run_cg(["check", "--chips", str(c_col), "--process", str(p_hasl)])
        record("CG04", "同总线 I2C 7-bit 撞址(44 vs 0x2C) → BLOCK(1)；异总线同址不误报(0)",
               c1 == 1 and "CHIP.I2C.ADDR_COLLISION" in o1 and c2 == 0, f"{o1[:120]} | {o2[:120]}")

        # 5) 含 EPAD 但未声明 epad_net → NEEDS_EVIDENCE(2)；非 GND 的 EPAD(SW) → WARN(0)
        c_ep = td / "epad.json"
        ch_ep = json.loads(json.dumps(tpl_data))
        ch_ep["chips"][0]["epad"] = {"has_epad": True, "epad_net": None}
        c_ep.write_text(json.dumps(ch_ep), encoding="utf-8")
        c1, o1 = run_cg(["check", "--chips", str(c_ep), "--process", str(p_hasl)])
        ch_ep["chips"][0]["epad"] = {"has_epad": True, "epad_net": "SW"}
        c_ep.write_text(json.dumps(ch_ep), encoding="utf-8")
        c2, o2 = run_cg(["check", "--chips", str(c_ep), "--process", str(p_hasl)])
        record("CG05", "EPAD 未声明网络 → NEEDS_EVIDENCE(2)；EPAD=SW 非 GND → CHIP.EPAD.NON_GND WARN(0)",
               c1 == 2 and "CHIP.EPAD.NET_UNKNOWN" in o1 and c2 == 0 and "CHIP.EPAD.NON_GND" in o2, f"{o1[:110]} | {o2[:110]}")

        # 6) 缺 datasheet 版本/章节溯源 → NEEDS_EVIDENCE(2)
        c_noprov = td / "noprov.json"
        ch_np = json.loads(json.dumps(tpl_data))
        ch_np["chips"][0]["datasheet_rev"] = ""
        c_noprov.write_text(json.dumps(ch_np), encoding="utf-8")
        c, o = run_cg(["check", "--chips", str(c_noprov), "--process", str(p_hasl)])
        record("CG06", "缺原厂 datasheet 溯源 → CHIP.PROVENANCE.MISSING NEEDS_EVIDENCE(2)",
               c == 2 and "CHIP.PROVENANCE.MISSING" in o, o[:180])

        # 7) Pin-to-Pin 替代料隐性差异拦截（Vref 0.6→0.8 / EN 极性反转 / 耐压缩水 / ESR 变严）→ BLOCK(1)
        f_orig = td / "orig.json"
        f_sub_bad = td / "sub_bad.json"
        f_sub_ok = td / "sub_ok.json"
        orig_ic = tpl_data["chips"][0]
        f_orig.write_text(json.dumps(orig_ic), encoding="utf-8")
        sub_bad = json.loads(json.dumps(orig_ic))
        sub_bad["mpn"] = "ALT-BUCK-BAD"
        sub_bad["power"]["vref_v"] = 0.8
        sub_bad["power"]["en_polarity"] = "active_low"
        sub_bad["power"]["vin_max_v"] = 18.0
        sub_bad["power"]["min_esr_ohm"] = 0.2
        f_sub_bad.write_text(json.dumps(sub_bad), encoding="utf-8")
        c1, o1 = run_cg(["compare-sub", "--orig", str(f_orig), "--sub", str(f_sub_bad)])
        sub_ok = json.loads(json.dumps(orig_ic))
        sub_ok["mpn"] = "ALT-BUCK-OK"
        sub_ok["power"]["vin_max_v"] = 36.0
        f_sub_ok.write_text(json.dumps(sub_ok), encoding="utf-8")
        c2, o2 = run_cg(["compare-sub", "--orig", str(f_orig), "--sub", str(f_sub_ok)])
        record("CG07", "替代料隐性差异(Vref/EN/Vin_max/ESR) → BLOCK(1)；更高耐压兼容料 → PASS(0)",
               c1 == 1 and all(k in o1 for k in ("VREF_DIFF", "EN_POLARITY_DIFF", "VIN_MAX_LOWER", "ESR_STRICTER")) and c2 == 0,
               f"{o1[:160]} | {o2[:100]}")

        # 8) export-placement 编译输出直接喂给 pcb_routing_guard.check_placement_constraints 联调 PASS
        f_place = td / "compiled_place.json"
        c1, o1 = run_cg(["export-placement", "--chips", str(tpl_path), "--out", str(f_place)])
        compiled = json.loads(f_place.read_text(encoding="utf-8")) if f_place.exists() else {}
        comps = {"unit": "mm", "components": [
            {"ref": "U1", "x": 10.0, "y": 10.0}, {"ref": "C1", "x": 12.0, "y": 10.0},
            {"ref": "U2", "x": 45.0, "y": 10.0}, {"ref": "L1", "x": 20.0, "y": 10.0},
        ]}
        rp = prg.check_placement_constraints(comps, compiled) if compiled else {"overall": "ERR"}
        record("CG08", "export-placement 编译结果与 pcb_routing_guard 端到端联调 PASS",
               c1 == 0 and rp["overall"] == "PASS" and rp["rule_count"] == 2, f"{o1} | {rp}")

        # 9) export-placement 默认拒绝覆盖已存在文件 → BLOCKED(2)
        c2, o2 = run_cg(["export-placement", "--chips", str(tpl_path), "--out", str(f_place)])
        record("CG09", "export-placement 拒绝覆盖已存在文件 → BLOCKED(2)",
               c2 == 2 and "拒绝覆盖" in o2, o2[:140])

        # 10) workflow TASKS 已注册 chip.check / chip.sub / chip.placement
        record("CG10", "workflow TASKS 完整注册 chip.check / chip.sub / chip.placement",
               all(k in wfm.TASKS for k in ("chip.check", "chip.sub", "chip.placement")))

        # 11) Fail-Closed：替代料缺少原芯片已声明的关键字段(vref_v/vin_max_v) → NEEDS_EVIDENCE(2)，不得静默 PASS
        f_sub_miss = td / "sub_miss.json"
        sub_miss = json.loads(json.dumps(orig_ic))
        sub_miss["mpn"] = "ALT-INCOMPLETE"
        sub_miss["power"]["vref_v"] = None
        sub_miss["power"]["vin_max_v"] = None
        f_sub_miss.write_text(json.dumps(sub_miss), encoding="utf-8")
        c, o = run_cg(["compare-sub", "--orig", str(f_orig), "--sub", str(f_sub_miss)])
        record("CG11", "替代料缺失关键参数(vref_v/vin_max_v) → NEEDS_EVIDENCE(2)，拒绝静默 PASS",
               c == 2 and "CHIP.SUB.FIELD_MISSING" in o, o[:180])

        # 12) 物理倒挂(vin_min>vin_max / continuous>peak)与自引用布局约束(target_ref==ref) → BLOCKED(2)
        f_bad1 = td / "bad_vin.json"
        b1 = json.loads(json.dumps(tpl_data))
        b1["chips"][0]["power"]["vin_min_v"] = 30.0
        f_bad1.write_text(json.dumps(b1), encoding="utf-8")
        f_bad2 = td / "bad_self.json"
        b2 = json.loads(json.dumps(tpl_data))
        b2["chips"][0]["placement_constraints"][0]["target_ref"] = "U1"
        f_bad2.write_text(json.dumps(b2), encoding="utf-8")
        c1, o1 = run_cg(["check", "--chips", str(f_bad1)])
        c2, o2 = run_cg(["export-placement", "--chips", str(f_bad2), "--out", str(td / "x.json")])
        record("CG12", "芯片卡供电倒挂与自引用布局约束 → BLOCKED(2)",
               c1 == 2 and c2 == 2 and "倒挂" in o1 and "自身" in o2, f"{o1[:80]} | {o2[:80]}")


# ───────────────────────── v0.29 冷启动审查专项加固回归 ─────────────────────────
def test_v029_audit_hardening():
    import chip_guard as cg
    import cli_client as cc
    import hw_calc as hc
    import pcb_routing_guard as prg

    # AU01: pcb_routing_guard 采集原生 pcb_PrimitiveHole 且 kind="hole" 无条件受保护
    cfg = prg.load_routing_rules()
    snap = prg.extract_protected_holes(
        {"holes": [{"id": "H1", "kind": "hole", "net": "", "x": 100, "y": 100, "hole_dia_mm": 1.0, "locked": False}]},
        cfg,
    )
    record("AU01", "pcb_routing_guard 含 pcb_PrimitiveHole 采集且原生 hole 图元受保护",
           "pcb_PrimitiveHole" in prg.LIVE_SNAPSHOT_JS and snap["hole_count"] == 1 and snap["holes"][0]["id"] == "H1",
           str(snap))

    # AU02: 内层上限 44 / 重复 ref 拒绝 / 缺 vias 证据报 BLOCKED(2) / 异网过孔不掩盖直角
    dup_err = False
    try:
        prg.check_placement_constraints(
            {"unit": "mm", "components": [{"ref": "U1", "x": 0, "y": 0}, {"ref": "U1", "x": 10, "y": 0}]},
            {"rules": [{"id": "R1", "type": "near", "ref_a": "U1", "ref_b": "U1", "max_mm": 5}]},
        )
    except ValueError:
        dup_err = True
    miss_via_err = False
    try:
        prg.check_power_widths(
            {"tracks": [{"id": "t1", "net": "VIN", "layer": 1, "width_mm": 1.0}]},
            {"nets": [{"net": "VIN", "min_width_mm": 0.5, "min_vias": 2}]},
            cfg,
        )
    except ValueError as e:
        miss_via_err = "NEEDS_EVIDENCE" in str(e)
    diff_net_via = prg.check_routing_angles({
        "tracks": [
            {"id": "a1", "net": "SDA", "layer": 1, "x1": 0, "y1": 0, "x2": 100, "y2": 0},
            {"id": "a2", "net": "SDA", "layer": 1, "x1": 100, "y1": 0, "x2": 100, "y2": 100},
        ],
        "via_centers": [{"net": "GND", "x": 100, "y": 0}],
    }, cfg)
    record("AU02", "内层<=44 / 重复ref报错 / 缺vias报NEEDS_EVIDENCE / 异网via不掩盖直角",
           "layer <= 44" in prg.LIVE_ROUTING_JS and "layer <= 46" not in prg.LIVE_ROUTING_JS
           and dup_err and miss_via_err and diff_net_via["overall"] == "BLOCK",
           f"dup={dup_err}, miss_via={miss_via_err}, diff_via={diff_net_via['overall']}")

    # AU03: rules_check 空规则提取 → BLOCKED(2)，且输出 LDI 阻焊桥提示
    P_DBL = {"layers": 2, "copper_oz": 1, "thickness_mm": 1.6, "surface": "ENIG", "edge": "routed", "mask_color": "green"}
    _, _, _, empty_notes, empty_code = rc.run({"Spacing": {}}, P_DBL)
    presets = json.loads((ROOT / "data" / "rule-presets" / "_all_raw.json").read_text(encoding="utf-8"))
    _, _, _, two_notes, two_code = rc.run(presets["JLCPCB Capability(Two Layers Board)"], P_DBL)
    record("AU03", "rules_check 空匹配 → BLOCKED(2) 不静默通过；双层预设附 LDI 阻焊桥提示",
           empty_code == 2 and two_code == 0 and any("阻焊桥口径提示" in n for n in two_notes),
           f"empty={empty_code}, two={two_code}, notes={two_notes[:2]}")

    # AU04: release.py 在 process.smt=standard 时缺少 --bom/--cpl → BLOCKED(2)
    with tempfile.TemporaryDirectory() as td:
        d = _proj(td)
        pf = d / "process.json"
        pr = json.loads(pf.read_text(encoding="utf-8"))
        pr["smt"] = "standard"
        pf.write_text(json.dumps(pr), encoding="utf-8")
        _confirm_all(d, ["process.json", "gerber.zip"])
        c, o = _cap(rel.main, [str(d), "--version", "V1.0", "--gerber", "gerber.zip"])
        record("AU04", "release 遇 SMT 工艺声明但缺 --bom/--cpl → BLOCKED(2)",
               c == 2 and "SMT" in o, o[:180])

    # AU05: gerber_guard 支持合法单层板（layers=1，仅有 GTL+GTS+GKO 无 GBL/GBS）
    base_pkg = load(BASE)
    single_pkg = {k: v for k, v in base_pkg.items()
                  if k not in ("Gerber_BottomLayer.GBL", "Gerber_BottomSolderMaskLayer.GBS",
                               "Gerber_BottomSilkscreenLayer.GBO", "Gerber_BottomPasteMaskLayer.GBP")}
    c, o = run_guard(single_pkg, process=_tmp_process({"layers": 1, "copper_oz": 1, "thickness_mm": 1.6, "surface": "HASL_LEADFREE"}))
    record("AU05", "gerber_guard 单层板(layers=1 仅顶层铜+阻焊) 推断 1 层且无层数/缺底层阻断",
           "推断层数 1" in o and "GB.LAYERS.MATCH" not in o and "GB.FILE.REQUIRED" not in o, o[:220])

    # AU06: gerber_guard 缺 --process 文件 → BLOCKED(2) 无 traceback；--extra-measurements 忽略 null/_说明
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        c_miss, o_miss = _cap(gg.main, [str(BASE), "--process", str(td / "no_such.json")])
        ext = td / "extra.json"
        ext.write_text(json.dumps({"_说明": "模板说明", "min_via_outer": None, "min_track_space": 0.15}), encoding="utf-8")
        c_ext, o_ext = _cap(gg.main, [str(BASE), "--process", str(PROC), "--extra-measurements", str(ext), "--json"])
        j_ext = json.loads(o_ext) if o_ext.strip().startswith("{") else {}
        meas_ext = j_ext.get("measurements", {})
        record("AU06", "gerber_guard 坏 --process 返回 BLOCKED(2)；--extra 忽略 null/_说明不覆盖实测",
               c_miss == 2 and "Traceback" not in o_miss and c_ext == 0
               and "_说明" not in meas_ext and meas_ext.get("min_via_outer") is not None and meas_ext.get("min_track_space") == 0.15,
               f"miss={c_miss} ext={c_ext} meas={meas_ext}")

    # AU07: hw_calc i2c-pullup fast_plus 默认 IOL=20mA 且 1.8V 低压自动按 0.2*VDD / 2mA
    def _run_hc(args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = hc.main(args)
        t = out.getvalue().strip()
        return code, (json.loads(t) if t.startswith("{") else {}), err.getvalue()

    cfp, dfp, _ = _run_hc(["i2c-pullup", "--vdd", "3.3", "--cb-pf", "200", "--mode", "fast_plus"])
    clv, dlv, _ = _run_hc(["i2c-pullup", "--vdd", "1.8", "--cb-pf", "100", "--mode", "fast"])
    record("AU07", "i2c-pullup fast_plus 默认 20mA 可行 PASS(0)；1.8V 低压默认 VOL=0.36V/IOL=2mA",
           cfp == 0 and dfp.get("inputs", {}).get("iol_ma") == 20.0 and 140 < dfp.get("rp_min_ohm", 0) < 150
           and clv == 0 and dlv.get("inputs", {}).get("iol_ma") == 2.0 and abs(dlv.get("inputs", {}).get("vol_v", 0) - 0.36) < 0.001,
           f"{dfp} | {dlv}")

    # AU08: hw_calc trace-width 区分推荐线宽压降，且拒绝极端低温 t_amb=-300
    ctw, dtw, _ = _run_hc(["trace-width", "--current", "2.0", "--temp-rise", "10", "--copper-oz", "1", "--length-mm", "100", "--max-drop-v", "0.05"])
    cbad, _, ebad = _run_hc(["trace-width", "--current", "1.0", "--temp-rise", "10", "--copper-oz", "1", "--length-mm", "10", "--tamb", "-300"])
    record("AU08", "trace-width 输出推荐线宽实际压降并标示热宽超限；极端低温 -300°C → BLOCKED(2)",
           ctw == 0 and dtw.get("thermal_width_exceeds_drop_limit") is True
           and abs(dtw.get("voltage_drop_at_recommended_v", 0) - 0.05) < 0.001 and cbad == 2,
           f"{dtw} | {cbad} {ebad[:80]}")

    # AU09: chip_guard compare-sub 拦截 I2C 改址与工艺收紧；替代料缺 epad_net → NEEDS_EVIDENCE(2)
    tpl = json.loads((ROOT / "assets" / "chip-card.template.json").read_text(encoding="utf-8"))
    mag_orig = json.loads(json.dumps(tpl["chips"][1]))
    mag_sub = json.loads(json.dumps(mag_orig))
    mag_sub["i2c"]["addr_7bit"] = "0x0D"
    mag_sub["process_constraints"]["no_ultrasonic_clean"] = True
    mag_sub["process_constraints"]["forbid_surface"] = ["ENIG", "OSP"]
    mag_sub["process_constraints"]["copper_keepout_layers"] = [1, 2, 3]
    r_diff = cg.compare_substitute(mag_orig, mag_sub)
    codes = {d["code"] for d in r_diff["diffs"]}
    ep_orig = json.loads(json.dumps(tpl["chips"][0]))
    ep_orig["epad"] = {"has_epad": True, "epad_net": "GND"}
    ep_sub = json.loads(json.dumps(ep_orig))
    ep_sub["epad"] = {"has_epad": True, "epad_net": None}
    r_ep = cg.compare_substitute(ep_orig, ep_sub)
    record("AU09", "chip_guard compare-sub 拦截 I2C 改址/工艺收紧；缺 epad_net → NEEDS_EVIDENCE",
           r_diff["overall"] == "BLOCK"
           and {"CHIP.SUB.I2C_ADDR_DIFF", "CHIP.SUB.SURFACE_FORBID_ADDED", "CHIP.SUB.PROCESS_STRICTER", "CHIP.SUB.KEEPOUT_ADDED"} <= codes
           and r_ep["overall"] == "NEEDS_EVIDENCE",
           f"codes={codes} ep={r_ep}")

    # AU10: chip_guard check 拒绝负电流与非正耐压 → BLOCKED(2)
    neg_cur = json.loads(json.dumps(tpl))
    neg_cur["chips"][0]["power"]["continuous_current_a"] = -0.1
    neg_v = json.loads(json.dumps(tpl))
    neg_v["chips"][0]["power"]["vin_max_v"] = 0
    ok_nc = ok_nv = False
    try:
        cg.check_chips(neg_cur)
    except ValueError:
        ok_nc = True
    try:
        cg.check_chips(neg_v)
    except ValueError:
        ok_nv = True
    record("AU10", "chip_guard check 拒绝负电流与非正 vin_max_v → ValueError/BLOCKED(2)",
           ok_nc and ok_nv, f"nc={ok_nc}, nv={ok_nv}")

    # AU11: cli_client exec 缺 JS 文件返回 BLOCKED(2) 无 traceback 且探活超时 <= 60s
    c_nf, o_nf = _cap(cc.main, ["exec", "/nonexistent_path_for_test_au11.js"])
    record("AU11", "cli_client exec 缺失文件 → BLOCKED(2) 无 traceback 且探活超时 <= 60s",
           c_nf == 2 and "BLOCKED:" in o_nf and "Traceback" not in o_nf and cc.PROBE_TIMEOUT_MS <= 60_000,
           f"code={c_nf} out={o_nf[:120]}")

    # AU12: workflow TASKS 已注册 release
    record("AU12", "workflow TASKS 已注册 release 任务", "release" in wfm.TASKS)


# ───────────────────────── v0.30 独立冷启动审查专项回归 ─────────────────────────
def test_v030_independent_audit_hardening():
    import copy
    import shlex
    import chip_guard as cg
    import cli_client as cc
    import drc_check as dc
    import export_bom_cpl as ebc
    import export_gerber as eg
    import gerber_parse as gp
    import hw_calc as hc
    import pcb_routing_guard as prg

    # AU13: SKILL.md 中所有 hw_calc.py 速查命令行冒烟可执行（防参数名漂移）
    sk_txt = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    hc_cmds = [ln.strip() for ln in sk_txt.splitlines() if "scripts/hw_calc.py " in ln and not ln.strip().startswith("#")]
    bad_cmds = []
    for cmd in hc_cmds:
        parts = shlex.split(cmd)
        idx = next(i for i, p in enumerate(parts) if p.endswith("hw_calc.py"))
        c, o = _cap(hc.main, parts[idx + 1:])
        if c not in (0, 1) or not o.strip().startswith("{"):
            bad_cmds.append(f"{cmd} -> {c} {o[:80]}")
    record("AU13", "SKILL.md 内全部 hw_calc.py 速查命令实跑通过(含 fanout-gap)",
           len(hc_cmds) >= 4 and not bad_cmds, "; ".join(bad_cmds))

    # AU14: gerber_guard 铜到板边扣半线宽 + G36..G37 铺铜轮廓入测距
    hdr = "%FSLAX45Y45*%\n%MOMM*%\n"
    gko = (hdr + "%ADD10C,0.1*%\nG54D10*\nG01X0Y0D02*\nG01X2000000Y0D01*\n"
           "G01X2000000Y2000000D01*\nG01X0Y2000000D01*\nG01X0Y0D01*\nM02*\n")
    # 1.0mm 宽走线中心距左板边 0.35mm → 外缘已伸出板外，应判 min_copper_to_edge == 0.0 (BLOCK)
    gtl_tr = hdr + "%ADD10C,1.0*%\nG54D10*\nG01X35000Y500000D02*\nG01X35000Y1500000D01*\nM02*\n"
    # G36..G37 铺铜距左板边 0.10mm → 应检出 0.10mm (BLOCK)
    gtl_reg = (hdr + "%ADD10C,0.2*%\nG36*\nG01X10000Y500000D02*\nG01X500000Y500000D01*\n"
               "G01X500000Y1000000D01*\nG01X10000Y1000000D01*\nG01X10000Y500000D01*\nG37*\nM02*\n")
    gts_empty = hdr + "M02*\n"
    pkg_tr = {k: v.encode("utf-8") for k, v in {
        "Gerber_TopLayer.GTL": gtl_tr, "Gerber_BottomLayer.GBL": gts_empty,
        "Gerber_BoardOutlineLayer.GKO": gko, "Gerber_TopSolderMaskLayer.GTS": gts_empty,
        "Gerber_BottomSolderMaskLayer.GBS": gts_empty}.items()}
    pkg_reg = dict(pkg_tr, **{"Gerber_TopLayer.GTL": gtl_reg.encode("utf-8")})
    m_tr, st_tr = _gstat(pkg_tr)
    m_reg, st_reg = _gstat(pkg_reg)
    record("AU14", "gerber_guard 走线扣半线宽(0.35-0.5→0 BLOCK) 且 G36 铺铜贴边(0.1→BLOCK)",
           m_tr.get("min_copper_to_edge") == 0.0 and st_tr.get("PCB.EDGE.ROUTED") == "BLOCK"
           and m_reg.get("min_copper_to_edge") == 0.1 and st_reg.get("PCB.EDGE.ROUTED") == "BLOCK",
           f"tr={m_tr.get('min_copper_to_edge')}/{st_tr.get('PCB.EDGE.ROUTED')} reg={m_reg.get('min_copper_to_edge')}/{st_reg.get('PCB.EDGE.ROUTED')}")

    # AU15: 椭圆插件焊盘按短边算焊环 + 顶底分层取最小焊环不被大顶焊盘掩盖
    gtl_oval = hdr + "%ADD10O,1.2X3.0*%\nG54D10*\nG01X1000000Y1000000D03*\nM02*\n"
    gtl_big = hdr + "%ADD10C,2.0*%\nG54D10*\nG01X1000000Y1000000D03*\nM02*\n"
    gbl_small = hdr + "%ADD10C,1.2*%\nG54D10*\nG01X1000000Y1000000D03*\nM02*\n"
    drl_th = ";TYPE=PLATED\nM48\nMETRIC,LZ,0000.00000\nT01C1.00000\n%\nG05\nG90\nT01\nX10Y10\nM30\n"
    drl_via_empty = ";TYPE=PLATED\nM48\nMETRIC,LZ,0000.00000\n%\nM30\n"
    pkg_oval = {k: v.encode("utf-8") for k, v in {
        "Gerber_TopLayer.GTL": gtl_oval, "Gerber_BottomLayer.GBL": gtl_oval,
        "Gerber_BoardOutlineLayer.GKO": gko, "Gerber_TopSolderMaskLayer.GTS": gts_empty,
        "Gerber_BottomSolderMaskLayer.GBS": gts_empty, "Drill_PTH_Through.DRL": drl_th,
        "Drill_PTH_Through_Via.DRL": drl_via_empty}.items()}
    pkg_asym = dict(pkg_oval, **{
        "Gerber_TopLayer.GTL": gtl_big.encode("utf-8"),
        "Gerber_BottomLayer.GBL": gbl_small.encode("utf-8"),
    })
    m_ov, st_ov = _gstat(pkg_oval)
    m_as, st_as = _gstat(pkg_asym)
    record("AU15", "椭圆焊盘按短边算焊环(0.1mm BLOCK) 且顶大底小焊盘取底层最小焊环(0.1mm BLOCK)",
           m_ov.get("min_th_annular") == 0.1 and st_ov.get("PCB.TH.ANNULAR_MIN") == "BLOCK"
           and m_as.get("min_th_annular") == 0.1 and st_as.get("PCB.TH.ANNULAR_MIN") == "BLOCK",
           f"ov={m_ov.get('min_th_annular')} as={m_as.get('min_th_annular')}")

    # AU16: 丝印同面配对(顶丝印不与底焊盘误报) + 负片 .GP1 排除正片线宽 + Rect 90° 旋转宽高交换
    gto_at_10 = hdr + "%ADD10C,0.15*%\nG54D10*\nG01X1000000Y900000D02*\nG01X1000000Y1100000D01*\nM02*\n"
    gbs_at_10 = hdr + "%ADD10C,1.2*%\nG54D10*\nG01X1000000Y1000000D03*\nM02*\n"
    gts_far = hdr + "%ADD10C,1.2*%\nG54D10*\nG01X1500000Y1000000D03*\nM02*\n"
    pkg_side = {k: v.encode("utf-8") for k, v in {
        "Gerber_TopLayer.GTL": gts_far, "Gerber_BottomLayer.GBL": gbs_at_10,
        "Gerber_BoardOutlineLayer.GKO": gko, "Gerber_TopSolderMaskLayer.GTS": gts_far,
        "Gerber_BottomSolderMaskLayer.GBS": gbs_at_10, "Gerber_TopSilkscreenLayer.GTO": gto_at_10}.items()}
    _it_s, m_s, _n_s, _ = gg.check_package(pkg_side, {"layers": 2, "copper_oz": 1})
    # 负片 .GP1 含 0.05mm 细隔离线不应污染正片 min_track_width
    gp1_neg = hdr + "%ADD10C,0.05*%\nG54D10*\nG01X100000Y100000D02*\nG01X500000Y100000D01*\nM02*\n"
    gtl_02 = hdr + "%ADD10C,0.20*%\nG54D10*\nG01X500000Y500000D02*\nG01X900000Y500000D01*\nM02*\n"
    pkg_neg = {k: v.encode("utf-8") for k, v in {
        "Gerber_TopLayer.GTL": gtl_02, "Gerber_BottomLayer.GBL": gtl_02,
        "Gerber_InnerLayer1.GP1": gp1_neg, "Gerber_InnerLayer2.G2": gtl_02,
        "Gerber_BoardOutlineLayer.GKO": gko, "Gerber_TopSolderMaskLayer.GTS": gts_far,
        "Gerber_BottomSolderMaskLayer.GBS": gts_far}.items()}
    _it_n, m_n, n_n, _ = gg.check_package(pkg_neg, {"layers": 4, "copper_oz": 1})
    rect_rot = gp._p_rect("1.0X0.4X90", 1.0)
    record("AU16", "丝印同面配对不跨面误报 / 负片.GP1不混正片线宽 / Rect 90°旋转正确交换宽高",
           m_s.get("min_silk_to_pad", 0) > 4.0 and m_n.get("min_track_width") == 0.2
           and any("负片" in x for x in n_n)
           and abs(rect_rot["w"] - 0.4) < 0.001 and abs(rect_rot["h"] - 1.0) < 0.001,
           f"silk={m_s.get('min_silk_to_pad')} neg_w={m_n.get('min_track_width')} rot={rect_rot}")

    # AU17: rules_check 解析 unit=mil 换算 + 缺 2.5oz 核心线宽段返回 BLOCKED(2)
    presets = json.loads((ROOT / "data" / "rule-presets" / "_all_raw.json").read_text(encoding="utf-8"))
    P_DBL = {"layers": 2, "copper_oz": 1, "thickness_mm": 1.6, "surface": "ENIG", "edge": "routed", "mask_color": "green"}
    mil_cfg = copy.deepcopy(presets["JLCPCB Capability(Two Layers Board)"])
    mil_cfg["Physics"]["Track"]["copperThickness1oz"]["unit"] = "mil"
    mil_cfg["Physics"]["Track"]["copperThickness1oz"]["form"]["strokeWidthMin"] = 3.0  # 0.0762mm < 0.10mm
    st_mil, c_mil, *_ = _rc(mil_cfg, P_DBL)
    _, c_25, *_ = _rc(presets["JLCPCB Capability(Two Layers Board)"], {**P_DBL, "copper_oz": 2.5})
    record("AU17", "rules_check unit=mil 3mil→0.0762mm BLOCK(1)；缺 2.5oz 线宽/间距段 → BLOCKED(2)",
           c_mil == 1 and st_mil.get("PCB.TRACE.WIDTH_MIN") == "BLOCK" and c_25 == 2,
           f"mil={c_mil}/{st_mil.get('PCB.TRACE.WIDTH_MIN')} c25={c_25}")

    # AU18: pcb_routing_guard 三叉分支 45° 锐角与焊盘中心 29° 锐角均报 PCB.ROUTE.ACUTE_ANGLE BLOCK(1)
    rcfg = prg.load_routing_rules()
    tri = prg.check_routing_angles({
        "tracks": [
            {"id": "t1", "net": "N1", "layer": 1, "x1": 0, "y1": 0, "x2": 100, "y2": 0},
            {"id": "t2", "net": "N1", "layer": 1, "x1": 100, "y1": 0, "x2": 200, "y2": 0},
            {"id": "t3", "net": "N1", "layer": 1, "x1": 100, "y1": 0, "x2": 170, "y2": 70},
        ],
    }, rcfg)
    pad_ac = prg.check_routing_angles({
        "tracks": [
            {"id": "p1", "net": "N1", "layer": 1, "x1": 0, "y1": 0, "x2": 100, "y2": 0},
            {"id": "p2", "net": "N1", "layer": 1, "x1": 100, "y1": 0, "x2": 10, "y2": 50},
        ],
        "pad_centers": [{"net": "N1", "x": 100, "y": 0, "layer": 1}],
    }, rcfg)
    record("AU18", "三叉分支锐角与焊盘中心锐角均检出 PCB.ROUTE.ACUTE_ANGLE BLOCK",
           tri["overall"] == "BLOCK" and tri["acute_angle_count"] >= 1
           and pad_ac["overall"] == "BLOCK" and pad_ac["acute_angle_count"] == 1,
           f"tri={tri['acute_angle_count']} pad_ac={pad_ac['acute_angle_count']}")

    # AU19: 布局 BBox 边缘距(LQFP-64+电容PASS) + verify_holes 拦网名/类型篡改 + check_power_widths 去空格
    pl_rep = prg.check_placement_constraints(
        {"unit": "mm", "components": [
            {"ref": "U1", "x": 10, "y": 10, "bbox": [5, 5, 15, 15]},
            {"ref": "C1", "x": 17, "y": 10, "bbox": [16, 9, 18, 11]},
        ]},
        {"rules": [{"id": "DECAP", "type": "near", "ref_a": "C1", "ref_b": "U1", "max_mm": 3.0}]},
    )
    vh_rep = prg.verify_holes(
        {"holes": [{"id": "H1", "kind": "hole", "net": "", "x": 100, "y": 100, "hole_dia_mil": 118.1, "locked": True}]},
        {"holes": [{"id": "H1", "kind": "pad_hole", "net": "VIN", "x": 100, "y": 100, "hole_dia_mil": 118.1, "locked": True}]},
        rcfg,
    )
    vh_codes = {i["code"] for i in vh_rep["issues"]}
    pw_rep = prg.check_power_widths(
        {"tracks": [{"id": "t1", "net": " VIN ", "layer": 1, "width_mm": 0.8}]},
        {"nets": [{"net": "VIN", "min_width_mm": 0.5}]},
        rcfg,
    )
    record("AU19", "布局支持 BBox 边缘距 / verify_holes 拦网名和类型变化 / power 线宽自动 strip 网名",
           pl_rep["overall"] == "PASS" and pl_rep["results"][0]["metric"] == "bbox_edge"
           and {"PCB.MECH.HOLE_NET_CHANGED", "PCB.MECH.HOLE_KIND_CHANGED"} <= vh_codes
           and pw_rep["overall"] == "PASS",
           f"pl={pl_rep['results']} vh={vh_codes} pw={pw_rep['overall']}")

    # AU20: chip_guard 空输入拒绝假 PASS / 载流缩水 BLOCK / UNKNOWN epad & 缺溯源 NEEDS_EVIDENCE / HASL 前缀匹配
    r_empty = cg.compare_substitute({}, {})
    tpl = json.loads((ROOT / "assets" / "chip-card.template.json").read_text(encoding="utf-8"))
    orig_ic = copy.deepcopy(tpl["chips"][0])
    sub_low_i = copy.deepcopy(orig_ic)
    sub_low_i["power"]["continuous_current_a"] = 0.5
    sub_low_i["power"]["peak_current_a"] = 1.0
    r_low_i = cg.compare_substitute(orig_ic, sub_low_i)
    low_codes = {d["code"] for d in r_low_i["diffs"]}
    sub_unk = copy.deepcopy(orig_ic)
    orig_ep = copy.deepcopy(orig_ic); orig_ep["epad"] = {"has_epad": True, "epad_net": "GND"}
    sub_unk["epad"] = {"has_epad": True, "epad_net": "UNKNOWN"}
    r_unk = cg.compare_substitute(orig_ep, sub_unk)
    hasl_chips = copy.deepcopy(tpl)
    hasl_chips["chips"][1]["process_constraints"]["forbid_surface"] = ["HASL"]
    r_hasl = cg.check_chips(hasl_chips, {"layers": 2, "copper_oz": 1, "surface": "HASL_LEADFREE"})
    record("AU20", "chip_guard 拒空输入假PASS / 拦载流缩水 / 拦UNKNOWN epad / HASL前缀匹配HASL_LEADFREE",
           r_empty["overall"] == "NEEDS_EVIDENCE"
           and {"CHIP.SUB.CONT_CURRENT_LOWER", "CHIP.SUB.PEAK_CURRENT_LOWER"} <= low_codes
           and r_unk["overall"] == "NEEDS_EVIDENCE"
           and r_hasl["overall"] == "BLOCK",
           f"empty={r_empty['overall']} low={low_codes} unk={r_unk['overall']} hasl={r_hasl['overall']}")

    # AU22: spec_check 拦截 NaN / layers=0 / 缺失文件退 2 / 单层板 99oz BLOCK(1)
    nan_err = z_err = False
    try:
        sc.evaluate({"layers": 2, "copper_oz": 1}, {"min_track_width": float("nan")},
                    [(sc.load_json(sc.DATA / "jlc-pcb-capabilities.json"), "pcb")])
    except ValueError:
        nan_err = True
    try:
        sc.evaluate({"layers": 0, "copper_oz": 1}, {}, [(sc.load_json(sc.DATA / "jlc-pcb-capabilities.json"), "pcb")])
    except ValueError:
        z_err = True
    c_smiss, o_smiss = _cap(sc.main, ["--process", "/no_such_p.json", "--measurements", "/no_such_m.json"])
    res_1l, _, c_1l = sc.evaluate({"layers": 1, "copper_oz": 99}, {},
                                  [(sc.load_json(sc.DATA / "jlc-pcb-capabilities.json"), "pcb")], partial=True)
    record("AU22", "spec_check 拦 NaN / layers=0 / 缺文件退2 / 单层板99oz触发 PCB.COPPER.OUTER_SINGLE BLOCK(1)",
           nan_err and z_err and c_smiss == 2 and "Traceback" not in o_smiss
           and c_1l == 1 and any(r["rule_id"] == "PCB.COPPER.OUTER_SINGLE" and r["status"] == "BLOCK" for r in res_1l),
           f"nan={nan_err} z={z_err} miss={c_smiss} c1l={c_1l}")

    # AU23: release.py 拦截保留名 --extra README.txt + 强制 process.json 绑定 + README 同源
    with tempfile.TemporaryDirectory() as td:
        d = _proj(td)
        (d / "README.txt").write_text("user readme", encoding="utf-8")
        _confirm_all(d, ["process.json", "gerber.zip", "README.txt"])
        c_res, o_res = _cap(rel.main, [str(d), "--version", "V1.0", "--gerber", "gerber.zip", "--extra", "README.txt"])
    with tempfile.TemporaryDirectory() as td2:
        # 未绑定 process.json 必须拒绝
        d2 = _proj(td2)
        _confirm_all(d2, ["gerber.zip"])
        c_nb, o_nb = _cap(rel.main, [str(d2), "--version", "V1.0", "--gerber", "gerber.zip"])
    record("AU23", "release 拦保留名(README.txt)覆盖与未绑定 process.json → 均 BLOCKED(2)",
           c_res == 2 and "保留文件名" in o_res and c_nb == 2 and "process.json" in o_nb,
           f"res={c_res}:{o_res[:80]} | nb={c_nb}:{o_nb[:80]}")

    # AU24: cli_client save 遇 schErr 退 2；drc_check 遇 cats.count>0 且 errs==[] 退 2
    old_ex = cc.execute
    try:
        cc.execute = lambda *a, **k: {"schErr": "save failed"}
        c_sv, o_sv = _cap(cc.main, ["save"])
    finally:
        cc.execute = old_ex
    old_dex = dc.bc.execute
    try:
        dc.bc.execute = lambda *a, **k: {"docType": 3, "cats": [{"name": "Clearance", "count": 5}], "errs": [], "rule": "R"}
        c_dc, o_dc = _cap(dc.main, [])
    finally:
        dc.bc.execute = old_dex
    record("AU24", "cli_client save 遇错误退2；drc_check 分类count>0但明细为空退2",
           c_sv == 2 and "BLOCKED:" in o_sv and c_dc == 2 and "BLOCKED:" in o_dc,
           f"sv={c_sv} dc={c_dc}")

    # AU25: hw_calc i2c-pullup 拦截 Cb=800pF 超标 BLOCK(1) 且 1.8V fast_plus 不用 20mA
    c_cb, o_cb = _cap(hc.main, ["i2c-pullup", "--vdd", "3.3", "--cb-pf", "800", "--mode", "standard"])
    d_cb = json.loads(o_cb) if o_cb.strip().startswith("{") else {}
    c_fp18, o_fp18 = _cap(hc.main, ["i2c-pullup", "--vdd", "1.8", "--cb-pf", "100", "--mode", "fast_plus"])
    d_fp18 = json.loads(o_fp18) if o_fp18.strip().startswith("{") else {}
    record("AU25", "i2c-pullup Cb=800pF 超 UM10204 上限 BLOCK(1)；1.8V fast_plus 不误套 20mA",
           c_cb == 1 and d_cb.get("cb_within_spec") is False and d_fp18.get("inputs", {}).get("iol_ma") == 2.0,
           f"cb={c_cb}/{d_cb.get('cb_within_spec')} fp18={d_fp18.get('inputs')}")

    # AU26: bom_cpl_guard 拒绝小数 Quantity="2.5"
    with tempfile.TemporaryDirectory() as td:
        fb = Path(td) / "b.csv"
        fb.write_text("Comment,Designator,Footprint,Quantity\n10k,\"R1,R2\",0402,2.5\n", encoding="utf-8")
        c_q, o_q = _cap(bg.main, ["check", "--bom", str(fb)])
    record("AU26", "bom_cpl_guard 拒绝小数 Quantity=2.5 → BOM.QTY.MATCH BLOCK(1)",
           c_q == 1 and "BOM.QTY.MATCH" in o_q, o_q[:160])

    # AU27: export_gerber 拒覆盖已有 .manifest.json；export_bom_cpl 中途失败清理 BOM.native.csv
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "g.manifest.json").write_text("{}", encoding="utf-8")
        c_eg, o_eg = _cap(eg.main, ["--out", str(td / "g.zip")])
        old_ebex = ebc.bc.execute
        try:
            ebc.bc.execute = lambda *a, **k: {
                "docType": 3,
                "bom": {"size": 4, "b64": "YWJjZA=="},
                "cpl": {"size": 99, "b64": "YWJjZA=="},  # size 不匹配触发中途失败
            }
            c_eb, o_eb = _cap(ebc.main, ["--out-dir", str(td), "--prefix", "T"])
        finally:
            ebc.bc.execute = old_ebex
        cleaned = not (td / "T_BOM.native.csv").exists()
    record("AU27", "export_gerber 拒覆 .manifest.json；export_bom_cpl 失败自动清理半成品",
           c_eg == 2 and "拒绝覆盖" in o_eg and c_eb == 2 and cleaned,
           f"eg={c_eg} eb={c_eb} cleaned={cleaned}")


# ───────────────────────── 原理图美观性与可读性守卫 schematic_aesthetics_guard ─────────────────────────
def test_schematic_aesthetics_guard():
    import schematic_aesthetics_guard as sag

    def run_sag(payload):
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "sch.json"
            fp.write_text(json.dumps(payload), encoding="utf-8")
            c, o = _cap(sag.main, ["--input", str(fp)])
            return c, o, sag.audit_aesthetics(payload)

    clean = {
        "page": "Sheet1",
        "sheet_bbox": [0, 0, 1000, 700],
        "components": [
            {"ref": "U1", "bbox": [100, 100, 200, 200]},
            {"ref": "R1", "bbox": [300, 140, 340, 160]},
        ],
        "netflags": [
            {"id": "nf1", "net": "3V3", "x": 150, "y": 240, "rotation": 0},
            {"id": "nf2", "net": "GND", "x": 150, "y": 60, "rotation": 0},
        ],
        "texts": [
            {"id": "t1", "content": "Power Section", "rotation": 0, "bbox": [100, 260, 220, 280]},
            {"id": "t2", "content": "R1 10k", "rotation": 0, "bbox": [300, 170, 350, 185]},
        ],
        "wires": [
            # 合法错开 T 接与引脚边缘接入（不穿过内核）
            {"id": "w1", "net": "SIG", "line": [200, 150, 300, 150]},
            {"id": "w2", "net": "SIG", "line": [250, 150, 250, 220]},
        ],
    }

    # SA01: 整洁规范原理图 → PASS(0)
    c, o, r = run_sag(clean)
    record("SA01", "规范原理图(正交/T接/正向电源地/无压字/引脚边缘接入) → PASS(0)",
           c == 0 and r["overall"] == "PASS" and r["counts"]["blocks"] == 0 and r["counts"]["warns"] == 0,
           f"{c} {r}")

    # SA02: 非正交斜线 → BLOCK(1)
    p2 = json.loads(json.dumps(clean))
    p2["wires"].append({"id": "w_diag", "net": "SIG", "line": [400, 100, 450, 150]})
    c, o, r = run_sag(p2)
    record("SA02", "非正交斜线 → SCH.AESTH.NON_ORTHOGONAL_WIRE BLOCK(1)",
           c == 1 and any(i["code"] == "SCH.AESTH.NON_ORTHOGONAL_WIRE" for i in r["issues"]), o[:160])

    # SA03: 同网四线十字交叉结（两条正交直线十字相交）→ BLOCK(1)
    p3 = json.loads(json.dumps(clean))
    p3["wires"] = [
        {"id": "wx", "net": "3V3", "line": [400, 300, 600, 300]},
        {"id": "wy", "net": "3V3", "line": [500, 200, 500, 400]},
    ]
    c, o, r = run_sag(p3)
    record("SA03", "同网四线十字交叉结 → SCH.AESTH.FOUR_WAY_JUNCTION BLOCK(1)",
           c == 1 and any(i["code"] == "SCH.AESTH.FOUR_WAY_JUNCTION" for i in r["issues"]), o[:160])

    # SA04: 导线直接穿过器件本体内核 → BLOCK(1)
    p4 = json.loads(json.dumps(clean))
    p4["wires"].append({"id": "w_thru", "net": "N2", "line": [50, 150, 250, 150]})
    c, o, r = run_sag(p4)
    record("SA04", "导线穿过器件本体内核 → SCH.AESTH.WIRE_THROUGH_BODY BLOCK(1)",
           c == 1 and any(i["code"] == "SCH.AESTH.WIRE_THROUGH_BODY" for i in r["issues"]), o[:160])

    # SA05: 器件重叠与器件出框 → COMP_OVERLAP & OUT_OF_SHEET BLOCK(1)
    p5 = json.loads(json.dumps(clean))
    p5["components"].append({"ref": "U2", "bbox": [150, 150, 250, 250]})
    p5["components"].append({"ref": "U3", "bbox": [980, 100, 1050, 200]})
    c, o, r = run_sag(p5)
    codes5 = {i["code"] for i in r["issues"]}
    record("SA05", "器件重叠与出页框 → COMP_OVERLAP & OUT_OF_SHEET BLOCK(1)",
           c == 1 and {"SCH.AESTH.COMP_OVERLAP", "SCH.AESTH.OUT_OF_SHEET"} <= codes5, str(codes5))

    # SA06: 电源/GND 符号横插(90°)与倒插(180°) → NETFLAG_ORIENTATION WARN(0)
    p6 = json.loads(json.dumps(clean))
    p6["netflags"][0]["rotation"] = 90
    p6["netflags"][1]["rotation"] = 180
    c, o, r = run_sag(p6)
    nf_warns = [i for i in r["issues"] if i["code"] == "SCH.AESTH.NETFLAG_ORIENTATION"]
    record("SA06", "电源/GND 横插(90°)与倒插(180°) → NETFLAG_ORIENTATION WARN(0)",
           c == 0 and r["overall"] == "PASS_WITH_WARN" and len(nf_warns) == 2, str(nf_warns))

    # SA07: 倒字(180°) / 文本互压 / 导线压字 → WARN(0)
    p7 = json.loads(json.dumps(clean))
    p7["texts"].append({"id": "t_inv", "content": "INV", "rotation": 180, "bbox": [110, 265, 200, 285]})
    p7["wires"].append({"id": "w_txt", "net": "N3", "line": [280, 178, 380, 178]})
    c, o, r = run_sag(p7)
    codes7 = {i["code"] for i in r["issues"]}
    record("SA07", "倒字/文本重叠/导线压字 → TEXT_ROTATION & TEXT_OVERLAP & WIRE_OVER_TEXT WARN(0)",
           c == 0 and {"SCH.AESTH.TEXT_ROTATION", "SCH.AESTH.TEXT_OVERLAP", "SCH.AESTH.WIRE_OVER_TEXT"} <= codes7,
           str(codes7))

    # SA08: 极短碎折线(<4单位)与高占空比(>65%) → ZIGZAG_STAIR & DENSITY_HIGH WARN(0)
    p8 = json.loads(json.dumps(clean))
    p8["texts"] = []
    p8["wires"] = [{"id": "wz", "net": "N4", "line": [400, 670, 420, 670, 420, 672, 460, 672]}]
    p8["components"] = [{"ref": "BIG", "bbox": [50, 50, 950, 620]}]
    c, o, r = run_sag(p8)
    codes8 = {i["code"] for i in r["issues"]}
    record("SA08", "极短碎折段与高页面占空比 → ZIGZAG_STAIR & DENSITY_HIGH WARN(0)",
           c == 0 and {"SCH.AESTH.ZIGZAG_STAIR", "SCH.AESTH.DENSITY_HIGH"} <= codes8, str(codes8))

    # SA09: 缺文件/坏 JSON/拒绝覆盖 --json-out → BLOCKED(2)
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        fp = td / "ok.json"
        fp.write_text(json.dumps(clean), encoding="utf-8")
        out_exist = td / "rep.json"
        out_exist.write_text("{}", encoding="utf-8")
        c1, _ = _cap(sag.main, ["--input", str(td / "missing.json")])
        c2, o2 = _cap(sag.main, ["--input", str(fp), "--json-out", str(out_exist)])
    record("SA09", "缺失输入文件与拒绝覆盖 --json-out → 均返回 BLOCKED(2)",
           c1 == 2 and c2 == 2 and "拒绝覆盖" in o2, f"c1={c1} c2={c2} o2={o2[:80]}")

    # SA10: workflow TASKS 已注册 sch.aesthetics
    record("SA10", "workflow TASKS 已注册 sch.aesthetics",
           "sch.aesthetics" in wfm.TASKS and wfm.TASKS["sch.aesthetics"][0] == "schematic_aesthetics_guard.py")

    # SA11: 4.1.128 实测格式兼容：独立 4 元 segments 无伪斜线 + BBox 物理朝向(GND rot=270 朝下 PASS，rot=90 朝上 WARN) + rules_check 4.1.128 分层结构
    p411 = {
        "page": "P41128",
        "sheet_bbox": [0, 0, 1000, 700],
        "components": [],
        "texts": [],
        "netflags": [
            {"id": "g_ok", "net": "GND", "x": 110, "y": 590, "rotation": 270, "bbox": [99.5, 570.5, 120.5, 590.5]},
            {"id": "v_ok", "net": "SYS_3V3", "x": 935, "y": 345, "rotation": 90, "bbox": [929.5, 344.5, 940.5, 355.5]},
            {"id": "g_up", "net": "GND", "x": 315, "y": 380, "rotation": 90, "bbox": [304.5, 379.5, 325.5, 399.5]},
        ],
        "wires": [
            {"id": "w_411", "net": "RS485RW", "segments": [[135, 325, 135, 330], [135, 330, 105, 330], [135, 335, 135, 330]]},
        ],
    }
    r411 = sag.audit_aesthetics(p411)
    nf_ids = [i.get("rotation") for i in r411["issues"] if i["code"] == "SCH.AESTH.NETFLAG_ORIENTATION"]
    cfg_411 = {
        "Physics": {
            "Track": {"copperThickness1oz": {"unit": "mm", "form": {"status": 1, "data": {"1": {"minValue": 0.127}}}}},
            "Via Size": {"viaSize": {"unit": "mm", "form": {"viaInnerdiameterMin": 0.3, "viaOuterdiameterMin": 0.5}}},
        },
        "Spacing": {
            "Safe Spacing": {"copperThickness1oz": {
                "unit": "mm",
                "row": ["Track", "SMD Pad", "TH Pad", "Via", "Board Outline"],
                "tables": {"1": {"status": 1, "content": [
                    [0.102],
                    [0.152, 0.152],
                    [0.152, 0.152, 0.152],
                    [0.152, 0.152, 0.152, 0.152],
                    [0.3, 0.3, 0.3, 0.3],
                ]}},
            }},
            "Other Spacing": {"otherClearance": {"unit": "mm", "form": {"hole2Hole": 0.3}}},
        },
        "Expansion": {"Solder Mask Expansion": {"solderMaskExpansion": {"unit": "mm", "form": {"padToplayerExpansion": 0.051, "padBottomlayerExpansion": 0.051}}}},
    }
    st_411, c_411, m_411, _, _ = _rc(cfg_411, {"layers": 2, "copper_oz": 1, "thickness_mm": 1.6, "surface": "HASL_LEADFREE", "edge": "routed", "mask_color": "green"})
    record("SA11", "4.1.128 实测格式兼容(独立线段/BBox物理朝向/rules_check分层tables与data)",
           r411["counts"]["blocks"] == 0 and nf_ids == [90]
           and c_411 == 0 and m_411.get("min_track_width") == 0.127 and m_411.get("min_track_space") == 0.102,
           f"r411={r411['counts']} nf={nf_ids} rc={c_411} meas={m_411}")

    # SA12: netflag 互重叠与压器件本体 → SCH.AESTH.NETFLAG_OVERLAP WARN(0)
    p_nfov = {
        "page": "P_NFOV",
        "sheet_bbox": [0, 0, 1000, 700],
        "components": [{"ref": "U1", "bbox": [100, 100, 200, 200]}],
        "texts": [],
        "wires": [],
        "netflags": [
            {"id": "nf_a", "net": "SYS_3V3", "x": 830, "y": 615, "rotation": 90, "bbox": [824.5, 614.5, 835.5, 625.5]},
            {"id": "nf_b", "net": "GND", "x": 830, "y": 635, "rotation": 0, "bbox": [819.5, 615.5, 840.5, 625.5]},
            {"id": "nf_c", "net": "GND", "x": 150, "y": 160, "rotation": 0, "bbox": [140, 140, 160, 155]},
        ],
    }
    r_nfov = sag.audit_aesthetics(p_nfov)
    ov_issues = [i for i in r_nfov["issues"] if i["code"] == "SCH.AESTH.NETFLAG_OVERLAP"]
    record("SA12", "netflag 互重叠与压器件本体 → SCH.AESTH.NETFLAG_OVERLAP WARN(0)",
           r_nfov["overall"] == "PASS_WITH_WARN" and len(ov_issues) == 2, str(ov_issues))

    # C13: cli_client health 输出全部存活 sessions 列表防多窗口误写
    old_disc, old_list, old_pick = cc.discover, cc.list_alive_sessions, cc._pick_session
    try:
        cc.discover = lambda: {"service": "lceda-cli", "edaConnected": True, "versionMatch": True, "cli": "fake", "doctor": {}}
        cc.list_alive_sessions = lambda cli: [
            {"sessionId": "s1", "origin": "user", "title": "BoardA", "status": "alive"},
            {"sessionId": "s2", "origin": "user", "title": "BoardB", "status": "alive"},
        ]
        cc._pick_session = lambda cli: "s1"
        c13, o13 = _cap(cc.main, ["health"])
        j13 = json.loads(o13) if o13.strip().startswith("{") else {}
    finally:
        cc.discover, cc.list_alive_sessions, cc._pick_session = old_disc, old_list, old_pick
    record("C13", "cli_client health 输出全部存活会话 sessions(含 title) 防多窗口误写",
           c13 == 0 and len(j13.get("sessions") or []) == 2 and j13["sessions"][1]["title"] == "BoardB", str(j13)[:160])

    # V33A: pcb_routing_guard 识别自动布线焊盘微折线(<=2mil)并给出 pad_micro_stub 提示（仍 BLOCK）
    import pcb_routing_guard as prg
    rt_stub_data = {
        "tracks": [
            {"id": "long1", "net": "N1", "layer": 1, "x1": 100.0, "y1": 100.0, "x2": 160.0, "y2": 100.0},
            {"id": "stub1", "net": "N1", "layer": 1, "x1": 160.0, "y1": 100.0, "x2": 159.5, "y2": 99.3},
        ],
        "polylines": [],
        "pad_centers": [{"x": 159.5, "y": 99.3, "layer": 1, "net": "N1"}],
        "via_centers": [],
    }
    r_stub = prg.check_routing_angles(rt_stub_data, prg.load_routing_rules())
    v0 = r_stub["violations"][0] if r_stub["violations"] else {}
    record("V33A", "pcb_routing_guard 焊盘微折线标注 hint=pad_micro_stub 与 pad_target（仍保持 BLOCK）",
           r_stub["overall"] == "BLOCK" and r_stub.get("pad_micro_stub_count") == 1
           and v0.get("hint") == "pad_micro_stub" and v0.get("stub_track_id") == "stub1"
           and v0.get("pad_target") == [159.5, 99.3], str(r_stub))

    # V33B: drc_check 支持 --overwrite 且在 Netlist Error 时打印 SC-06 同步提示
    import drc_check as dc
    old_dc_exec = dc.bc.execute
    try:
        dc.bc.execute = lambda code, **kw: {
            "docType": 3,
            "rule": "JLCPCB",
            "cats": [{"name": "Netlist Error", "count": 1}],
            "errs": [{"category": "Netlist Error", "errorType": "Netlist Error", "objType": "Netlist Error",
                      "rule": "Import Changes", "net": None, "obj": None, "obj2": None, "x": None, "y": None, "layers": None}],
        }
        with tempfile.TemporaryDirectory() as td:
            outp = Path(td) / "drc.json"
            outp.write_text("{}", encoding="utf-8")
            c_dc, o_dc = _cap(dc.main, ["--json-out", str(outp), "--overwrite"])
    finally:
        dc.bc.execute = old_dc_exec
    record("V33B", "drc_check 支持 --overwrite 并对 Netlist Error 给出 SC-06 网表同步提示",
           c_dc == 1 and "SC-06" in o_dc and "sch_Netlist.getNetlist" in o_dc, f"c={c_dc} o={o_dc[:160]}")

    # V33C: known-pitfalls.json 已收录 v0.33 全部 4 条实测坑（SC-06/SC-07/SC-08/PC-05）且均含 evidence
    kp = json.loads((ROOT / "data" / "known-pitfalls.json").read_text(encoding="utf-8"))
    kp_by_id = {p["id"]: p for p in kp.get("pitfalls", [])}
    need_kp = ("SC-06", "SC-07", "SC-08", "PC-05")
    ok_kp = all(k in kp_by_id and bool(kp_by_id[k].get("evidence")) for k in need_kp)
    record("V33C", "known-pitfalls.json 收录 SC-06/SC-07/SC-08/PC-05 且均附实测 evidence", ok_kp, str(list(kp_by_id)))


# ───────────────────────── v0.34 资深硬件工程师复查专项回归 ─────────────────────────
def test_v034_hw_review_hardening():
    import copy
    import chip_guard as cg
    import drc_check as dc
    import hw_calc as hc
    import pcb_routing_guard as prg
    import schematic_aesthetics_guard as sag

    # V34A: drc_check 未传 --overwrite 时拒绝覆盖已有 --json-out 文件 → BLOCKED(2)
    old_dc_exec = dc.bc.execute
    try:
        dc.bc.execute = lambda code, **kw: {"docType": 3, "rule": "JLCPCB", "cats": [], "errs": []}
        with tempfile.TemporaryDirectory() as td:
            outp = Path(td) / "drc.json"
            outp.write_text('{"old": true}', encoding="utf-8")
            c_no, o_no = _cap(dc.main, ["--json-out", str(outp)])
            unchanged = '"old": true' in outp.read_text(encoding="utf-8")
    finally:
        dc.bc.execute = old_dc_exec
    record("V34A", "drc_check 未传 --overwrite 时拒绝覆盖已有 --json-out → BLOCKED(2)",
           c_no == 2 and "拒绝覆盖" in o_no and unchanged, f"c={c_no} o={o_no[:120]}")

    # V34B: schematic_aesthetics_guard 无名线跨线不误报四线十字结，且负电源(-12V/VEE)朝下 PASS、朝上 WARN
    p_sch = {
        "page": "P_V34",
        "sheet_bbox": [0, 0, 1000, 700],
        "components": [],
        "texts": [],
        "netflags": [
            {"id": "nf_neg_ok", "net": "-12V", "x": 100, "y": 200, "rotation": 0, "bbox": [90, 180, 110, 200]},
            {"id": "nf_vee_bad", "net": "AVEE", "x": 200, "y": 200, "rotation": 0, "bbox": [190, 200, 210, 220]},
        ],
        "wires": [
            # 两条无名导线(net="")合法十字跨过（端点不在交点）不应误报 BLOCK
            {"id": "wu1", "net": "", "line": [300, 300, 500, 300]},
            {"id": "wu2", "net": "", "line": [400, 200, 400, 400]},
        ],
    }
    r_sch = sag.audit_aesthetics(p_sch)
    nf_warns = [i["net"] for i in r_sch["issues"] if i["code"] == "SCH.AESTH.NETFLAG_ORIENTATION"]
    record("V34B", "无名线跨线不误报四线十字结；负电源(-12V/AVEE)要求朝下",
           r_sch["counts"]["blocks"] == 0 and nf_warns == ["AVEE"], str(r_sch["issues"]))

    # V34C: gerber_guard 长条形板边矩形焊盘(平行板边,短边距边0.35mm)精确算边距不误报 BLOCK
    hdr = "%FSLAX45Y45*%\n%MOMM*%\n"
    gko = (hdr + "%ADD10C,0.1*%\nG54D10*\nG01X0Y0D02*\nG01X2000000Y0D01*\n"
           "G01X2000000Y2000000D01*\nG01X0Y2000000D01*\nG01X0Y0D01*\nM02*\n")
    # 焊盘 0.6 x 4.0mm 位于 x=0.65, y=10 -> 左边 x=0.35mm 距左板边 0.35mm >= 0.2mm (旧外接圆会算 0.65-2.0=0 BLOCK)
    gtl = hdr + "%ADD10R,0.6X4.0*%\nG54D10*\nG01X65000Y1000000D03*\nM02*\n"
    gts = hdr + "%ADD10R,0.7X4.1*%\nG54D10*\nG01X65000Y1000000D03*\nM02*\n"
    pkg_rect = {k: v.encode("utf-8") for k, v in {
        "Gerber_TopLayer.GTL": gtl, "Gerber_BottomLayer.GBL": gtl, "Gerber_BoardOutlineLayer.GKO": gko,
        "Gerber_TopSolderMaskLayer.GTS": gts, "Gerber_BottomSolderMaskLayer.GBS": gts}.items()}
    m_rect, st_rect = _gstat(pkg_rect)
    record("V34C", "板边长条矩形焊盘(0.6x4.0mm,距边0.35mm)精确算外接框边距 → EDGE.ROUTED PASS",
           st_rect.get("PCB.EDGE.ROUTED") == "PASS" and abs(m_rect.get("min_copper_to_edge", 0) - 0.35) < 0.01,
           f"{m_rect.get('min_copper_to_edge')} {st_rect.get('PCB.EDGE.ROUTED')}")

    # V34D: pcb_routing_guard 中段 T 接 45° 锐角不再漏报 → PCB.ROUTE.ACUTE_ANGLE BLOCK
    rcfg = prg.load_routing_rules()
    r_mid = prg.check_routing_angles({
        "tracks": [
            {"id": "base", "net": "VIN", "layer": 1, "x1": 0, "y1": 0, "x2": 200, "y2": 0},
            {"id": "tap45", "net": "VIN", "layer": 1, "x1": 100, "y1": 0, "x2": 150, "y2": 50},
        ]
    }, rcfg)
    record("V34D", "45° 斜线中段 T 接长线(未打断) → 拆点捕获 PCB.ROUTE.ACUTE_ANGLE BLOCK",
           r_mid["overall"] == "BLOCK" and r_mid["acute_angle_count"] >= 1, str(r_mid))

    # V34E: pcb_routing_guard check_power_widths 支持铺铜供电、短辅助支路 WARN、以及过孔空间聚类拦截孤立单孔
    r_pw_cluster = prg.check_power_widths(
        {
            "unit": "mm",
            "tracks": [
                {"id": "main", "net": "VIN", "layer": 1, "width_mm": 0.8, "x1": 0, "y1": 0, "x2": 40, "y2": 0},
                {"id": "en_tap", "net": "VIN", "layer": 1, "width_mm": 0.2, "x1": 10, "y1": 0, "x2": 10, "y2": 3},
            ],
            "pours": [{"id": "p_3v3", "net": "3V3", "layer": 2}],
            "via_centers": [
                # 两颗 VIN 过孔相距 30mm（分属两个独立换层簇，每簇仅 1 孔 < min_vias=2）
                {"net": "VIN", "x": 5, "y": 0, "hole_dia_mm": 0.3},
                {"net": "VIN", "x": 35, "y": 0, "hole_dia_mm": 0.3},
            ],
        },
        {
            "nets": [
                {"net": "VIN", "min_width_mm": 0.5, "min_vias": 2, "allow_branch_max_len_mm": 5.0, "branch_min_width_mm": 0.15},
                {"net": "3V3", "min_width_mm": 0.3},
            ]
        },
        rcfg,
    )
    vcodes = {v["code"] for v in r_pw_cluster["violations"]}
    wcodes = {w["code"] for w in r_pw_cluster["warnings"]}
    record("V34E", "电源审计：铺铜供电不误报、短支路记WARN、孤立单孔簇拦 PCB.POWER.VIA_CLUSTER_TOO_FEW",
           r_pw_cluster["overall"] == "BLOCK"
           and "PCB.POWER.VIA_CLUSTER_TOO_FEW" in vcodes
           and "PCB.POWER.NET_UNROUTED" not in vcodes
           and "PCB.POWER.TRACE_TOO_THIN" not in vcodes
           and {"PCB.POWER.THIN_BRANCH", "PCB.POWER.POUR_ONLY"} <= wcodes,
           f"v={vcodes} w={wcodes}")

    # V34F: hw_calc Buck 防短路限流 Isat / ton_min BLOCK / LDO Vdropout BLOCK / ESD 断电域顶起 BLOCK
    def _hc(args):
        c, o = _cap(hc.main, args)
        return c, (json.loads(o) if o.strip().startswith("{") else {})

    c_bk, d_bk = _hc(["buck-inductor", "--vin-max", "24", "--vout", "3.3", "--iout", "1.0", "--fsw-khz", "2000",
                      "--ilim-max", "3.5", "--ton-min-ic-ns", "80"])
    c_ldo, d_ldo = _hc(["ldo-thermal", "--vin", "3.5", "--vout", "3.3", "--iload", "0.1", "--rja", "80", "--tamb", "40", "--vdropout", "0.3"])
    c_esd, d_esd = _hc(["esd-backfeed", "--v-high", "3.3", "--v-low", "0", "--r-series", "10000", "--vlow-load-ma", "0.1"])
    record("V34F", "hw_calc 拦截 Buck ton_min 超限与 ILIM 饱和 / LDO Vdropout 不足 / ESD 断电域顶起",
           c_bk == 1 and d_bk.get("recommended_isat_min_a", 0) >= 3.85 and d_bk.get("i_rms_a", 0) > 1.0
           and c_ldo == 1 and c_esd == 1 and d_esd.get("rail_lift_risk") is True,
           f"bk={c_bk}/{d_bk.get('recommended_isat_min_a')} ldo={c_ldo} esd={c_esd}")

    # V34G: hw_calc 过孔按钻径核算 / 晶振起振负阻 GM / I2C 并联已有上拉 / bulk-cap / clearance
    c_v1, d_v1 = _hc(["via-current", "--current", "2.0", "--drill-mm", "0.15", "--plating-um", "20"])
    c_v2, d_v2 = _hc(["via-current", "--current", "2.0", "--drill-mm", "0.4", "--plating-um", "20"])
    c_gm, d_gm = _hc(["crystal-cl", "--c1-pf", "22", "--c2-pf", "22", "--esr-ohm", "80", "--freq-mhz", "24", "--c0-pf", "5", "--gm-ma-per-v", "2.0"])
    c_i2c, d_i2c = _hc(["i2c-pullup", "--vdd", "3.3", "--cb-pf", "100", "--mode", "fast", "--existing-pullup-ohm", "1500", "--added-pullup-ohm", "1500"])
    c_bc, d_bc = _hc(["bulk-cap", "--i-peak", "1.0", "--duration-us", "100", "--cap-uf", "10", "--esr-ohm", "0.1", "--max-drop-v", "0.2"])
    c_cl, d_cl = _hc(["clearance", "--voltage-peak", "100", "--coating", "coated", "--actual-gap-mm", "0.1"])
    record("V34G", "hw_calc 孔径载流(0.15mm需孔>0.4mm) / 晶振GM<5 BLOCK / I2C并联过小 BLOCK / bulk-cap与clearance BLOCK",
           c_v1 == 0 and c_v2 == 0 and d_v1.get("recommended_min_vias", 0) > d_v2.get("recommended_min_vias", 0)
           and c_gm == 1 and c_i2c == 1 and c_bc == 1 and c_cl == 1 and d_cl.get("high_voltage_expert_required") is True,
           f"v={d_v1.get('recommended_min_vias')}/{d_v2.get('recommended_min_vias')} gm={c_gm} i2c={c_i2c} bc={c_bc} cl={c_cl}")

    # V34H: jlc-pcb-capabilities 多层板厚与 4 层 1.5oz 精确拦截；rules_check 外层 2oz + 内层 0.5oz 不误杀内层细线
    st_4l_thin = ev({**P2, "layers": 4, "thickness_mm": 0.6}, {})[0]
    st_4l_15oz = ev({**P2, "layers": 4, "copper_oz": 1.5}, {})[0]
    st_6l_15oz = ev({**P2, "layers": 6, "copper_oz": 1.5}, {})[0]
    cfg_4l_2oz = {
        "Physics": {
            "Track": {"copperThickness2oz": {"unit": "mm", "form": {"data": {"1": {"minValue": 0.203}, "15": {"minValue": 0.127}}}}},
            "Via Size": {"viaSize": {"unit": "mm", "form": {"viaInnerdiameterMin": 0.2, "viaOuterdiameterMin": 0.4}}},
        },
        "Spacing": {
            "Safe Spacing": {"copperThickness2oz": {
                "unit": "mm",
                "row": ["Track", "SMD Pad", "TH Pad", "Via", "Board Outline"],
                "tables": {
                    "1": {"content": [[0.203], [0.203, 0.203], [0.203, 0.203, 0.203], [0.203, 0.203, 0.203, 0.203], [0.3, 0.3, 0.3, 0.3]]},
                    "15": {"content": [[0.102], [0.102, 0.102], [0.102, 0.102, 0.102], [0.102, 0.102, 0.102, 0.102], [0.3, 0.3, 0.3, 0.3]]},
                },
            }},
            "Other Spacing": {"otherClearance": {"unit": "mm", "form": {"hole2Hole": 0.3}}},
        },
        "Expansion": {"Solder Mask Expansion": {"solderMaskExpansion": {"unit": "mm", "form": {"padToplayerExpansion": 0.051, "padBottomlayerExpansion": 0.051}}}},
    }
    st_2oz_in, c_2oz_in, _, notes_2oz, _ = _rc(cfg_4l_2oz, {**P2, "layers": 4, "copper_oz": 2, "inner_copper_oz": 0.5})
    record("V34H", "4层不支持0.6mm板厚与1.5oz外铜(6层支持1.5oz)；4层外2oz/内0.5oz不误杀内层0.127mm线宽",
           st_4l_thin.get("PCB.BOARD.THICKNESS_4L", {}).get("status") == "BLOCK"
           and st_4l_15oz.get("PCB.COPPER.OUTER_4L", {}).get("status") == "BLOCK"
           and st_6l_15oz.get("PCB.COPPER.OUTER_MULTI", {}).get("status") == "PASS"
           and c_2oz_in == 0 and st_2oz_in.get("PCB.TRACE.WIDTH_MIN.INNER") == "PASS",
           f"4l_thin={st_4l_thin.get('PCB.BOARD.THICKNESS_4L')} 2oz_in={c_2oz_in}/{st_2oz_in}")

    # V34I: chip_guard compare-sub 拦温度等级缩水 / 开关频率变化 / 热阻恶化 / 静态电流大增 / 关键脚序变化
    tpl = json.loads((ROOT / "assets" / "chip-card.template.json").read_text(encoding="utf-8"))
    orig_u1 = copy.deepcopy(tpl["chips"][0])
    sub_u1 = copy.deepcopy(orig_u1)
    sub_u1["temp_min_c"] = 0
    sub_u1["key_pins"]["FB"] = "5"
    sub_u1["power"]["fsw_khz"] = 1200
    sub_u1["power"]["r_theta_ja_c_per_w"] = 180
    sub_u1["power"]["iq_ua"] = 500
    r_sub_ext = cg.compare_substitute(orig_u1, sub_u1)
    ext_codes = {d["code"] for d in r_sub_ext["diffs"]}
    record("V34I", "chip_guard compare-sub 拦截商业级顶工业级 / FSW / 热阻 / Iq / 关键脚序变化",
           r_sub_ext["overall"] == "BLOCK"
           and {"CHIP.SUB.TEMP_RANGE_NARROWER", "CHIP.SUB.PINOUT_DIFF", "CHIP.SUB.FSW_DIFF",
                "CHIP.SUB.THERMAL_WORSE", "CHIP.SUB.IQ_HIGHER"} <= ext_codes,
           str(ext_codes))

    # V34J: bom_cpl_guard 识别 BOM DNP 告警与 CPL 绝对原点偏移告警
    bom_dnp = "Comment,Designator,Footprint\n10k DNP,R1,0402\n"
    cpl_off = "Designator,Mid X,Mid Y,Layer,Rotation\nR1,150.0,150.0,T,0\n"
    c_dnp, o_dnp = run_bc(bom_dnp, cpl_off, ["--gerber", str(BASE)])
    record("V34J", "bom_cpl_guard 检出 DNP 告警(BOM.DNP.NOTE) 与绝对坐标偏移告警(CPL.ORIGIN.OFFSET)",
           c_dnp == 0 and "BOM.DNP.NOTE" in o_dnp and "CPL.ORIGIN.OFFSET" in o_dnp, o_dnp[:240])


def test_v035_orthogonal_45_chamfer():
    import pcb_routing_guard as prg
    rcfg = prg.load_routing_rules()

    # V35A: 标准短线正交(0°/90°) + 45° 短切角(<=4.0mm) + Polyline 圆弧 ARC → PASS(0)
    r_ok = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [
            {"id": "h1", "net": "SPI_SCK", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 10.0, "y2": 0.0},
            {"id": "c1", "net": "SPI_SCK", "layer": 1, "x1": 10.0, "y1": 0.0, "x2": 11.0, "y2": 1.0},
            {"id": "v1", "net": "SPI_SCK", "layer": 1, "x1": 11.0, "y1": 1.0, "x2": 11.0, "y2": 12.0},
        ],
        "polylines": [
            {"id": "arc1", "net": "RF", "layer": 1, "raw_polygon": [0, 5, "L", 4, 5, "ARC", 90, 6, 7, "L", 6, 12]},
        ],
    }, rcfg)
    record("V35A", "短线正交(0°/90°)+45°短切角(<=4mm)+圆弧ARC → PASS(0)",
           r_ok["overall"] == "PASS" and r_ok["non_45_angle_count"] == 0 and r_ok["long_45_diagonal_count"] == 0,
           str(r_ok))

    # V35B: 任意角度斜拉线(如 26.57° 飞线直连) → PCB.ROUTE.NON_45_ANGLE BLOCK(1)
    r_non45 = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [
            {"id": "slash1", "net": "UART_TX", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 10.0, "y2": 5.0},
        ],
    }, rcfg)
    v_non45 = [v["code"] for v in r_non45["violations"]]
    record("V35B", "任意角度斜线(26.57°) → PCB.ROUTE.NON_45_ANGLE BLOCK(1)",
           r_non45["overall"] == "BLOCK" and r_non45["non_45_angle_count"] == 1 and "PCB.ROUTE.NON_45_ANGLE" in v_non45,
           str(r_non45))

    # V35C: 6mm 密脚/关键回路 45° 逃逸不误杀(PASS)；单段及拆段共线超长 45° 跨区斜线(>10mm) → LONG_DIAGONAL WARN
    r_fanout_ok = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [
            {"id": "d_ok", "net": "SW", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 4.2, "y2": 4.2},
        ],
    }, rcfg)
    r_long1 = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [
            {"id": "d_long", "net": "BUS0", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 9.0, "y2": 9.0},
        ],
    }, rcfg)
    r_long_split = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [
            {"id": "d1", "net": "BUS1", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 4.0, "y2": 4.0},
            {"id": "d2", "net": "BUS1", "layer": 1, "x1": 4.0, "y1": 4.0, "x2": 8.0, "y2": 8.0},
        ],
    }, rcfg)
    record("V35C", "6mm 45° 关键短回路不误杀(PASS)；单段及拆段超长 45° 跨区斜线(>10mm) → LONG_DIAGONAL WARN",
           r_fanout_ok["overall"] == "PASS"
           and r_long1["overall"] == "PASS_WITH_WARN" and r_long1["long_45_diagonal_count"] == 1
           and r_long_split["overall"] == "PASS_WITH_WARN" and r_long_split["long_45_diagonal_count"] == 1
           and r_long_split["warnings"][0]["code"] == "PCB.ROUTE.LONG_DIAGONAL"
           and len(r_long_split["warnings"][0]["track_ids"]) == 2,
           f"ok={r_fanout_ok['overall']} single={r_long1['overall']} split={r_long_split}")

    # V35D: S 形走线(两段独立 45° 短切角被正交段隔开)不误合并 PASS；CLI 同时清晰输出 BLOCK(NON_45_ANGLE) 与 WARN(LONG_DIAGONAL)
    r_sjog = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [
            {"id": "s1", "net": "D0", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 5.0, "y2": 0.0},
            {"id": "c1", "net": "D0", "layer": 1, "x1": 5.0, "y1": 0.0, "x2": 11.0, "y2": 6.0},
            {"id": "s2", "net": "D0", "layer": 1, "x1": 11.0, "y1": 6.0, "x2": 20.0, "y2": 6.0},
            {"id": "c2", "net": "D0", "layer": 1, "x1": 20.0, "y1": 6.0, "x2": 26.0, "y2": 12.0},
            {"id": "s3", "net": "D0", "layer": 1, "x1": 26.0, "y1": 12.0, "x2": 35.0, "y2": 12.0},
        ],
    }, rcfg)
    with tempfile.TemporaryDirectory() as td:
        fbad = Path(td) / "bad_diag.json"
        fbad.write_text(json.dumps({
            "unit": "mm",
            "tracks": [
                {"id": "bad_ang", "net": "N_ANG", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 8.0, "y2": 3.0},
                {"id": "bad_d45", "net": "N_D45", "layer": 1, "x1": 0.0, "y1": 10.0, "x2": 9.0, "y2": 19.0},
            ],
        }), encoding="utf-8")
        c_cli, o_cli = _cap(prg.main, ["check-routing", "--input", str(fbad)])
    record("V35D", "S 形独立 45° 段不误合并(PASS)；CLI 清晰输出 NON_45_ANGLE(BLOCK) 与 LONG_DIAGONAL(WARN)",
           r_sjog["overall"] == "PASS" and c_cli == 1
           and "PCB.ROUTE.NON_45_ANGLE" in o_cli and "PCB.ROUTE.LONG_DIAGONAL" in o_cli,
           f"sjog={r_sjog['overall']} cli={c_cli} out={o_cli[:200]}")


def test_v036_routing_stability_efficiency():
    import pcb_routing_guard as prg
    rcfg = prg.load_routing_rules()

    # V36A: 悬空死端残线(complete_topology=True) → DANGLING_STUB BLOCK(1)；焊盘/圆弧/同网铺铜端点不误报 PASS
    r_stub_bad = prg.check_routing_angles({
        "unit": "mm",
        "complete_topology": True,
        "tracks": [
            {"id": "t_ok", "net": "CLK", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 10.0, "y2": 0.0},
            {"id": "t_dead", "net": "CLK", "layer": 1, "x1": 5.0, "y1": 0.0, "x2": 5.0, "y2": 3.0},
        ],
        "pad_centers": [
            {"net": "CLK", "layer": 1, "x": 0.0, "y": 0.0},
            {"net": "CLK", "layer": 1, "x": 10.0, "y": 0.0},
        ],
    }, rcfg)
    r_stub_ok = prg.check_routing_angles({
        "unit": "mm",
        "complete_topology": True,
        "tracks": [
            {"id": "t1", "net": "RF", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 5.0, "y2": 0.0},
            {"id": "t_gnd", "net": "GND", "layer": 2, "x1": 0.0, "y1": 2.0, "x2": 4.0, "y2": 2.0},
        ],
        "pad_centers": [{"net": "RF", "layer": 1, "x": 0.0, "y": 0.0}],
        "arc_endpoints": [{"net": "RF", "layer": 1, "x": 5.0, "y": 0.0}],
        "pours": [{"id": "pg", "net": "GND", "layer": 2}],
    }, rcfg)
    record("V36A", "悬空死端残线 → DANGLING_STUB BLOCK(1)；焊盘/圆弧/同网铺铜端点不误报 PASS",
           r_stub_bad["overall"] == "BLOCK" and r_stub_bad["dangling_stub_count"] == 1
           and r_stub_bad["violations"][0]["code"] == "PCB.ROUTE.DANGLING_STUB"
           and r_stub_ok["overall"] == "PASS" and r_stub_ok["dangling_stub_count"] == 0,
           f"bad={r_stub_bad['dangling_stub_count']} ok={r_stub_ok}")

    # V36B: 信号过孔距最近 GND 回流孔 8mm (>5mm) → VIA_NO_RETURN_GND WARN；2mm 内补地孔 → PASS
    r_ret_warn = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [{"id": "s1", "net": "SPI_MOSI", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 10.0, "y2": 0.0}],
        "via_centers": [
            {"net": "SPI_MOSI", "x": 10.0, "y": 0.0},
            {"net": "GND", "x": 18.0, "y": 0.0},
        ],
    }, rcfg)
    r_ret_ok = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [{"id": "s1", "net": "SPI_MOSI", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 10.0, "y2": 0.0}],
        "via_centers": [
            {"net": "SPI_MOSI", "x": 10.0, "y": 0.0},
            {"net": "GND", "x": 12.0, "y": 0.0},
        ],
    }, rcfg)
    record("V36B", "换层信号过孔 8mm 无回流地孔 → VIA_NO_RETURN_GND WARN；2mm 内补地孔 → PASS",
           r_ret_warn["overall"] == "PASS_WITH_WARN" and r_ret_warn["via_no_return_gnd_count"] == 1
           and r_ret_ok["overall"] == "PASS" and r_ret_ok["via_no_return_gnd_count"] == 0,
           f"warn={r_ret_warn['via_no_return_gnd_count']} ok={r_ret_ok['via_no_return_gnd_count']}")

    # V36C: 双层板底层有 GND 铺铜且走 22mm 非地长线 → REF_PLANE_CUT WARN；四层板(含内层15)不误报 PASS
    r_cut_2l = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [{"id": "b1", "net": "UART_RX", "layer": 2, "x1": 0.0, "y1": 0.0, "x2": 22.0, "y2": 0.0}],
        "pours": [{"id": "p_bot", "net": "GND", "layer": 2}],
    }, rcfg)
    r_cut_4l = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [{"id": "b1", "net": "UART_RX", "layer": 2, "x1": 0.0, "y1": 0.0, "x2": 22.0, "y2": 0.0}],
        "pours": [
            {"id": "p_bot", "net": "GND", "layer": 2},
            {"id": "p_in1", "net": "GND", "layer": 15},
        ],
    }, rcfg)
    record("V36C", "双层板底层 22mm 非地长线割地 → REF_PLANE_CUT WARN；四层板不误报 PASS",
           r_cut_2l["overall"] == "PASS_WITH_WARN" and r_cut_2l["ref_plane_cut_count"] == 1
           and r_cut_4l["overall"] == "PASS" and r_cut_4l["ref_plane_cut_count"] == 0,
           f"2l={r_cut_2l['ref_plane_cut_count']} 4l={r_cut_4l['ref_plane_cut_count']}")

    # V36D: 单信号网 6 颗过孔(>4) → EXCESSIVE_VIAS WARN；电源/地网(3V3/GND)多颗过孔不误报 PASS
    r_vias = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [{"id": "t1", "net": "I2C_SDA", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 10.0, "y2": 0.0}],
        "via_centers": (
            [{"net": "I2C_SDA", "x": float(i), "y": 0.0} for i in range(6)]
            + [{"net": "3V3", "x": float(i), "y": 2.0} for i in range(8)]
            + [{"net": "GND", "x": float(i), "y": 1.0} for i in range(8)]
        ),
    }, rcfg)
    exc_nets = [w["net"] for w in r_vias["warnings"] if w["code"] == "PCB.ROUTE.EXCESSIVE_VIAS"]
    record("V36D", "信号网 6 颗过孔 → EXCESSIVE_VIAS WARN；3V3/GND 多孔豁免不误报",
           r_vias["overall"] == "PASS_WITH_WARN" and r_vias["excessive_via_net_count"] == 1 and exc_nets == ["I2C_SDA"],
           str(r_vias["warnings"]))

    # V36E: CLI 全量格式化输出所有稳定性/效率违例码（DANGLING_STUB BLOCK + 三类新 WARN）
    with tempfile.TemporaryDirectory() as td:
        fmix = Path(td) / "mix_v36.json"
        fmix.write_text(json.dumps({
            "unit": "mm",
            "complete_topology": True,
            "tracks": [
                {"id": "t_d", "net": "SIG_A", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 6.0, "y2": 0.0},
                {"id": "t_cut", "net": "SIG_B", "layer": 2, "x1": 0.0, "y1": 5.0, "x2": 20.0, "y2": 5.0},
            ],
            "pad_centers": [
                {"net": "SIG_A", "layer": 1, "x": 0.0, "y": 0.0},
                {"net": "SIG_B", "layer": 2, "x": 0.0, "y": 5.0},
                {"net": "SIG_B", "layer": 2, "x": 20.0, "y": 5.0},
            ],
            "via_centers": (
                [{"net": "SIG_C", "x": 20.0 + float(i) * 0.5, "y": 0.0} for i in range(5)]
                + [{"net": "GND", "x": 0.0, "y": 0.0}]
            ),
            "pours": [{"id": "pg", "net": "GND", "layer": 2}],
        }), encoding="utf-8")
        c_m, o_m = _cap(prg.main, ["check-routing", "--input", str(fmix)])
    want_codes = ("PCB.ROUTE.DANGLING_STUB", "PCB.ROUTE.REF_PLANE_CUT", "PCB.ROUTE.VIA_NO_RETURN_GND", "PCB.ROUTE.EXCESSIVE_VIAS")
    record("V36E", "CLI check-routing 同时清晰输出 DANGLING_STUB / REF_PLANE_CUT / VIA_NO_RETURN_GND / EXCESSIVE_VIAS",
           c_m == 1 and all(code in o_m for code in want_codes), o_m[:260])


def test_v037_absorbed_patterns():
    import hw_calc as hc
    import pcb_routing_guard as prg
    rcfg = prg.load_routing_rules()

    def _hc(args):
        c, o = _cap(hc.main, args)
        return c, (json.loads(o) if o.strip().startswith("{") else {})

    # V37A: hw_calc boost-inductor 正常升压(5V->12V@0.5A PASS)、高占空比(3.3V->24V WARN)与限流不足(BLOCK)
    c_ok, d_ok = _hc(["boost-inductor", "--vin-min", "5", "--vout", "12", "--iout", "0.5", "--fsw-khz", "500", "--ilim-max", "3.0"])
    c_hi_d, d_hi_d = _hc(["boost-inductor", "--vin-min", "3.3", "--vout", "24", "--iout", "0.2", "--fsw-khz", "500"])
    c_lim, d_lim = _hc(["boost-inductor", "--vin-min", "12", "--vout", "24", "--iout", "1.0", "--fsw-khz", "500", "--ilim-max", "2.0"])
    record("V37A", "hw_calc boost-inductor 核算升压电感/输入峰值电流；高占空比 WARN，ILIM<Ipeak BLOCK",
           c_ok == 0 and d_ok.get("status") == "PASS" and d_ok.get("i_in_avg_a", 0) > 1.3 and d_ok.get("inductance_uh", 0) > 0
           and c_hi_d == 0 and d_hi_d.get("status") == "WARN" and d_hi_d.get("duty_cycle", 0) > 0.85
           and c_lim == 1 and d_lim.get("status") == "BLOCK",
           f"ok={c_ok}/{d_ok.get('i_peak_a')} hi={c_hi_d}/{d_hi_d.get('duty_cycle')} lim={c_lim}/{d_lim.get('status')}")

    # V37B: 重叠/异规格同心过孔 → PCB.ROUTE.CONCENTRIC_VIA WARN；正常间距过孔不误报
    r_conc = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [{"id": "t1", "net": "VIN", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 10.0, "y2": 0.0}],
        "via_centers": [
            {"net": "VIN", "x": 5.0, "y": 0.0, "hole_dia_mm": 0.3},
            {"net": "VIN", "x": 5.01, "y": 0.0, "hole_dia_mm": 0.5},
            {"net": "VIN", "x": 7.0, "y": 0.0, "hole_dia_mm": 0.3},
        ],
    }, rcfg)
    record("V37B", "同心/重叠过孔(间距0.01mm) → PCB.ROUTE.CONCENTRIC_VIA WARN",
           r_conc["overall"] == "PASS_WITH_WARN" and r_conc["concentric_via_count"] == 1
           and r_conc["warnings"][0]["code"] == "PCB.ROUTE.CONCENTRIC_VIA",
           str(r_conc["warnings"]))

    # V37C: 普通过孔落入 0603 贴片焊盘开窗 → VIA_IN_SMD_PAD WARN；QFN 散热大焊盘(3x3mm EPAD)热过孔豁免 PASS
    r_vip = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [{"id": "t1", "net": "SDA", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 10.0, "y2": 0.0}],
        "pad_centers": [
            {"net": "SDA", "layer": 1, "x": 2.0, "y": 0.0, "width_mm": 0.9, "height_mm": 0.8},
            {"net": "GND", "layer": 1, "x": 15.0, "y": 0.0, "width_mm": 3.0, "height_mm": 3.0},
        ],
        "via_centers": [
            {"net": "SDA", "x": 2.1, "y": 0.0},
            {"net": "GND", "x": 15.0, "y": 0.0},
            {"net": "GND", "x": 1.0, "y": 0.0},
        ],
    }, rcfg)
    vip_warns = [w for w in r_vip["warnings"] if w["code"] == "PCB.ROUTE.VIA_IN_SMD_PAD"]
    record("V37C", "0603 贴片盘中孔 → VIA_IN_SMD_PAD WARN；3x3mm 散热 EPAD 热过孔自动豁免",
           r_vip["overall"] == "PASS_WITH_WARN" and len(vip_warns) == 1 and vip_warns[0]["net"] == "SDA",
           str(r_vip["warnings"]))

    # V37D: CLI check-routing 清晰格式化输出 CONCENTRIC_VIA 与 VIA_IN_SMD_PAD（退出 0 PASS_WITH_WARN）
    with tempfile.TemporaryDirectory() as td:
        f37 = Path(td) / "v37.json"
        f37.write_text(json.dumps({
            "unit": "mm",
            "tracks": [{"id": "t1", "net": "N1", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 8.0, "y2": 0.0}],
            "pad_centers": [{"net": "N1", "layer": 1, "x": 4.0, "y": 0.0, "width_mm": 1.0, "height_mm": 0.6}],
            "via_centers": [
                {"net": "N1", "x": 4.0, "y": 0.0, "hole_dia_mm": 0.3},
                {"net": "N1", "x": 4.0, "y": 0.02, "hole_dia_mm": 0.4},
            ],
        }), encoding="utf-8")
        c37, o37 = _cap(prg.main, ["check-routing", "--input", str(f37)])
    record("V37D", "CLI check-routing 输出 CONCENTRIC_VIA 与 VIA_IN_SMD_PAD 预警(退出 0)",
           c37 == 0 and "PCB.ROUTE.CONCENTRIC_VIA" in o37 and "PCB.ROUTE.VIA_IN_SMD_PAD" in o37, o37[:240])


def test_v038_teardrop_guard():
    """v0.38：细走线接入焊盘（SMD/TH）泪滴收尾审计（过孔默认不报）与 PC-06 CLI 边界实测登记。"""
    import pcb_routing_guard as prg

    rcfg = prg.load_routing_rules()
    # V38A: 0.15mm 细走线接入 0.8mm SMD 焊盘 → TEARDROP_RECOMMENDED WARN；过孔/has_teardrops=True/0.5mm 粗线均不报 PASS
    r_td = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [{"id": "t1", "net": "SDA", "layer": 1, "width_mm": 0.15, "x1": 0.0, "y1": 0.0, "x2": 5.0, "y2": 0.0}],
        "pad_centers": [
            {"net": "SDA", "layer": 1, "x": 5.0, "y": 0.0, "width_mm": 0.8, "height_mm": 0.8, "is_th": False},
        ],
    }, rcfg)
    td_warns = [w for w in r_td["warnings"] if w["code"] == "PCB.ROUTE.TEARDROP_RECOMMENDED"]
    r_td_via = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [{"id": "t1", "net": "SDA", "layer": 1, "width_mm": 0.15, "x1": 0.0, "y1": 0.0, "x2": 5.0, "y2": 0.0}],
        "via_centers": [
            {"net": "SDA", "x": 5.0, "y": 0.0, "hole_dia_mm": 0.3, "outer_dia_mm": 0.6},
            {"net": "GND", "x": 4.0, "y": 0.0, "hole_dia_mm": 0.3, "outer_dia_mm": 0.6},
        ],
    }, rcfg)
    r_td_done = prg.check_routing_angles({
        "unit": "mm",
        "has_teardrops": True,
        "tracks": [{"id": "t1", "net": "SDA", "layer": 1, "width_mm": 0.15, "x1": 0.0, "y1": 0.0, "x2": 5.0, "y2": 0.0}],
        "pad_centers": [
            {"net": "SDA", "layer": 1, "x": 5.0, "y": 0.0, "width_mm": 0.8, "height_mm": 0.8, "is_th": False},
        ],
    }, rcfg)
    r_td_wide = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [{"id": "t1", "net": "5V", "layer": 1, "width_mm": 0.5, "x1": 0.0, "y1": 0.0, "x2": 5.0, "y2": 0.0}],
        "pad_centers": [
            {"net": "5V", "layer": 1, "x": 5.0, "y": 0.0, "width_mm": 0.8, "height_mm": 0.8, "is_th": False},
        ],
    }, rcfg)
    record("V38A", "0.15mm 细线接 0.8mm 焊盘 → TEARDROP_RECOMMENDED WARN；过孔/已加泪滴/0.5mm 粗线 PASS",
           r_td["overall"] == "PASS_WITH_WARN" and len(td_warns) == 1 and r_td["teardrop_candidate_count"] == 1
           and r_td_via["overall"] == "PASS" and r_td_via["teardrop_candidate_count"] == 0
           and r_td_done["overall"] == "PASS" and r_td_wide["overall"] == "PASS",
           f"td={r_td['warnings']} via={r_td_via['warnings']} done={r_td_done['overall']} wide={r_td_wide['overall']}")

    # V38B: known-pitfalls.json 收录 PC-06 且带实测 evidence
    kp = json.loads((ROOT / "data" / "known-pitfalls.json").read_text(encoding="utf-8"))
    pc06 = [p for p in kp.get("pitfalls", []) if p.get("id") == "PC-06"]
    record("V38B", "known-pitfalls.json 收录 PC-06（CLI 泪滴边界）且附实测 evidence",
           len(pc06) == 1 and bool(pc06[0].get("evidence")) and "TPcbTeardrop" in pc06[0].get("symptom", ""),
           str(pc06))


def test_v039_incremental_recheck():
    """v0.39：增量复核模式（--only-nets / --baseline），跳过已验未改动项避免重复全量重做。"""
    import pcb_routing_guard as prg
    import schematic_aesthetics_guard as sag
    import drc_check as dc

    # V39A: pcb_routing_guard --only-nets 只报改动网 + --baseline 精准分离新增与历史未变项
    rcfg = prg.load_routing_rules()
    base_data = {
        "unit": "mm",
        "tracks": [
            {"id": "old1", "net": "PA2", "layer": 2, "x1": 0.0, "y1": 0.0, "x2": 20.0, "y2": 0.0},
            {"id": "ok1", "net": "VDD12V", "layer": 1, "x1": 0.0, "y1": 5.0, "x2": 5.0, "y2": 5.0},
        ],
        "pours": [{"id": "pr2", "net": "GND", "layer": 2}],
    }
    cur_data = {
        "unit": "mm",
        "tracks": [
            {"id": "old1", "net": "PA2", "layer": 2, "x1": 0.0, "y1": 0.0, "x2": 20.0, "y2": 0.0},
            {"id": "new1", "net": "VDD12V", "layer": 1, "x1": 0.0, "y1": 5.0, "x2": 5.0, "y2": 5.0},
            {"id": "new2", "net": "VDD12V", "layer": 1, "x1": 5.0, "y1": 5.0, "x2": 5.0, "y2": 10.0},
        ],
        "pours": [{"id": "pr2", "net": "GND", "layer": 2}],
    }
    with tempfile.TemporaryDirectory() as td:
        fb = Path(td) / "base_r.json"
        fc = Path(td) / "cur_in.json"
        base_rep = prg.check_routing_angles(base_data, rcfg)
        fb.write_text(json.dumps(base_rep), encoding="utf-8")
        fc.write_text(json.dumps(cur_data), encoding="utf-8")
        c_only, o_only = _cap(prg.main, ["check-routing", "--input", str(fc), "--only-nets", "VDD12V"])
        c_diff, o_diff = _cap(prg.main, ["check-routing", "--input", str(fc), "--baseline", str(fb)])
    record("V39A", "pcb_routing_guard --only-nets 只审改动网 / --baseline 跳过历史未变项并报新增",
           c_only == 1 and "VDD12V" in o_only and "PA2" not in o_only
           and c_diff == 1 and "新增 BLOCK 1 / 新增 WARN 0" in o_diff and "跳过未变历史项 0 BLOCK + 1 WARN" in o_diff,
           f"only={o_only[:160]} | diff={o_diff[:160]}")

    # V39B: schematic_aesthetics_guard --baseline 精准跳过历史 WARN、仅报新增项
    base_sch = {
        "page": "P1", "sheet_bbox": [0, 0, 500, 500],
        "parts": [{"id": "p1", "ref": "R1", "x": 100, "y": 100, "bbox": [90, 90, 110, 110]}],
        "netflags": [{"id": "g1", "name": "GND", "net": "GND", "x": 100, "y": 80, "rotation": 90, "bbox": [100, 75, 115, 85]}],
        "texts": [], "wires": [{"id": "w1", "net": "N1", "line": [110, 100, 150, 100]}],
    }
    cur_sch = {
        "page": "P1", "sheet_bbox": [0, 0, 500, 500],
        "parts": [{"id": "p1", "ref": "R1", "x": 100, "y": 100, "bbox": [90, 90, 110, 110]}],
        "netflags": [{"id": "g1", "name": "GND", "net": "GND", "x": 100, "y": 80, "rotation": 90, "bbox": [100, 75, 115, 85]}],
        "texts": [], "wires": [{"id": "w1", "net": "N1", "line": [110, 100, 150, 120]}],
    }
    with tempfile.TemporaryDirectory() as td:
        sb = Path(td) / "base_s.json"
        sc = Path(td) / "cur_s.json"
        sb.write_text(json.dumps(sag.audit_aesthetics(base_sch, sag.load_aesthetics_rules())), encoding="utf-8")
        sc.write_text(json.dumps(cur_sch), encoding="utf-8")
        cs, os_txt = _cap(sag.main, ["--input", str(sc), "--baseline", str(sb)])
    record("V39B", "schematic_aesthetics_guard --baseline 只报新增排版缺陷并跳过历史 WARN",
           cs == 1 and "新增 BLOCK 1 / 新增 WARN 0" in os_txt and "跳过历史未变 1 项" in os_txt,
           os_txt[:200])

    # V39C: drc_check diff_drc_reports 精准分离新增/已消除/历史未变 DRC
    d_diff = dc.diff_drc_reports(
        {"errs": [{"category": "Clearance Error", "errorType": "Clearance Error", "net": "A", "obj": "e1", "obj2": "e2", "x": 10.0, "y": 20.0},
                  {"category": "Connection Error", "errorType": "Connection Error", "net": "B", "obj": "U1_1", "obj2": None, "x": 30.0, "y": 40.0}]},
        {"errs": [{"category": "Clearance Error", "errorType": "Clearance Error", "net": "A", "obj": "e1", "obj2": "e2", "x": 10.0, "y": 20.0},
                  {"category": "Clearance Error", "errorType": "Clearance Error", "net": "C", "obj": "e3", "obj2": "e4", "x": 50.0, "y": 60.0}]},
    )
    record("V39C", "drc_check diff_drc_reports 精准识别新增 1 条、已消除 1 条、跳过历史未变 1 条",
           len(d_diff["new_errs"]) == 1 and d_diff["new_errs"][0]["net"] == "C"
           and d_diff["resolved_count"] == 1 and d_diff["unchanged_count"] == 1,
           str(d_diff))

    # V39D: pcb_teardrop 官方圆弧泪滴全覆盖（SMD/TH圆盘/45°斜出/走线变宽/T接；过孔默认不加；NO_FILLS禁布区与异网自动避让；Fill豁免）
    import pcb_teardrop as ptd
    tcfg = ptd.load_teardrop_rules()
    td_geom = {
        "lines": [
            {"id": "l1", "net": "SDA", "layer": 1, "w": 8.0, "x1": 0.0, "y1": 0.0, "x2": 100.0, "y2": 0.0},
            {"id": "l2", "net": "SCL", "layer": 1, "w": 8.0, "x1": 0.0, "y1": 80.0, "x2": 100.0, "y2": 80.0},
            {"id": "l3", "net": "TX", "layer": 1, "w": 8.0, "x1": 0.0, "y1": 180.0, "x2": 100.0, "y2": 180.0},
            # 走线变宽 (20mil -> 10mil)
            {"id": "lw1", "net": "PWR", "layer": 1, "w": 20.0, "x1": 200.0, "y1": 0.0, "x2": 260.0, "y2": 0.0},
            {"id": "lw2", "net": "PWR", "layer": 1, "w": 10.0, "x1": 260.0, "y1": 0.0, "x2": 340.0, "y2": 0.0},
            # T 形连接
            {"id": "tm", "net": "CLK", "layer": 1, "w": 10.0, "x1": 200.0, "y1": 100.0, "x2": 340.0, "y2": 100.0},
            {"id": "tb", "net": "CLK", "layer": 1, "w": 10.0, "x1": 270.0, "y1": 100.0, "x2": 270.0, "y2": 180.0},
            # 位于 NO_FILLS 禁布区内的焊盘走线（必须跳过）
            {"id": "l_ko", "net": "MAG", "layer": 1, "w": 8.0, "x1": 500.0, "y1": 0.0, "x2": 580.0, "y2": 0.0},
        ],
        "vias": [
            {"id": "v1", "net": "TX", "x": 0.0, "y": 180.0, "hole": 12.0, "dia": 24.0},
        ],
        "pads": [
            {"id": "p1", "net": "SDA", "layer": 1, "x": 0.0, "y": 0.0, "w": 30.0, "h": 30.0, "rotation": 0, "shape": "RECT", "hole": 0.0, "is_th": False},
            {"id": "p2", "net": "SCL", "layer": 12, "x": 0.0, "y": 80.0, "w": 1.0, "h": 39.4, "rotation": 0, "shape": "ELLIPSE", "hole": 23.6, "is_th": True},
            {"id": "p_ko", "net": "MAG", "layer": 1, "x": 500.0, "y": 0.0, "w": 30.0, "h": 30.0, "rotation": 0, "shape": "RECT", "hole": 0.0, "is_th": False},
        ],
        "regions": [
            {"id": "rg1", "layer": 12, "ruleType": [6, 7], "poly": ["R", 470.0, 40.0, 120.0, 80.0, 0, 0]},
        ],
    }
    td_plan = ptd.plan_teardrops(td_geom, tcfg)
    td_plan_with_via = ptd.plan_teardrops(td_geom, tcfg, include_vias=True)
    r_cov = prg.check_routing_angles({
        "unit": "pcb_mil",
        "tracks": [{"id": "l1", "net": "SDA", "layer": 1, "width_mil": 8.0, "x1": 0.0, "y1": 0.0, "x2": 100.0, "y2": 0.0}],
        "pad_centers": [{"net": "SDA", "layer": 1, "x": 0.0, "y": 0.0, "width_mil": 30.0, "height_mil": 30.0, "is_th": False}],
        "fill_centers": [{"net": "SDA", "layer": 1, "x": 0.0, "y": 0.0}],
    }, prg.load_routing_rules())
    record("V39D", "pcb_teardrop 官方圆弧全覆盖(SMD/ELLIPSE圆盘/变宽/T接) + 过孔默认=0 + NO_FILLS禁布区避让 + Fill豁免",
           td_plan["shape"] == "arc" and td_plan["smd_pad_count"] == 1 and td_plan["th_pad_count"] == 1
           and td_plan["trace_step_count"] == 1 and td_plan["t_junction_count"] == 1 and td_plan["via_count"] == 0
           and td_plan["skipped_clearance_count"] == 1
           and td_plan["items"][0]["polygon"][2] == "L" and len(td_plan["items"][0]["polygon"]) > 15
           and td_plan_with_via["via_count"] == 1 and r_cov["teardrop_candidate_count"] == 0,
           f"smd={td_plan['smd_pad_count']} th={td_plan['th_pad_count']} tr={td_plan['trace_step_count']} tj={td_plan['t_junction_count']} via={td_plan['via_count']} skip={td_plan['skipped_clearance_count']} wvia={td_plan_with_via['via_count']} cov={r_cov['teardrop_candidate_count']}")


def test_v040_pad_center_exit_and_diff_pairs():
    """v0.40：贴片焊盘边正中正交出线守卫 + 差分对等长/耦合距离/过孔对称/线宽一致性审计。"""
    import pcb_routing_guard as prg

    rcfg = prg.load_routing_rules()
    # V40A: 贴片焊盘 45° 拐角斜出与偏心出线 → PAD_CORNER_EXIT WARN；边正中正交直出 → PASS
    r_bad_exit = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [
            {"id": "t_diag", "net": "S1", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 3.0, "y2": 3.0},
            {"id": "t_off", "net": "S2", "layer": 1, "x1": 10.0, "y1": 0.35, "x2": 15.0, "y2": 0.35},
            {"id": "t_ok", "net": "S3", "layer": 1, "x1": 20.0, "y1": 0.0, "x2": 25.0, "y2": 0.0},
        ],
        "pad_centers": [
            {"net": "S1", "layer": 1, "x": 0.0, "y": 0.0, "width_mm": 0.9, "height_mm": 0.8},
            {"net": "S2", "layer": 1, "x": 10.0, "y": 0.0, "width_mm": 0.9, "height_mm": 0.8},
            {"net": "S3", "layer": 1, "x": 20.0, "y": 0.0, "width_mm": 0.9, "height_mm": 0.8},
        ],
    }, rcfg)
    pe_warns = [w for w in r_bad_exit["warnings"] if w["code"] == "PCB.ROUTE.PAD_CORNER_EXIT"]
    pe_nets = sorted(w["net"] for w in pe_warns)
    record("V40A", "焊盘拐角斜出(S1)与偏心出线(S2) → PAD_CORNER_EXIT WARN；边正中正交出线(S3)不误报",
           r_bad_exit["pad_corner_exit_count"] == 2 and pe_nets == ["S1", "S2"],
           str(pe_warns))

    # V40B: 差分对自动配对与显式规则：检出长度差/耦合过宽/过孔不对称/线宽不一致；紧耦合等长对称差分对 PASS
    dp_bad = prg.check_diff_pairs({
        "unit": "mm",
        "tracks": [
            {"id": "p1", "net": "USB_DP", "layer": 1, "width_mm": 0.2, "x1": 0.0, "y1": 0.0, "x2": 10.0, "y2": 0.0},
            {"id": "n1", "net": "USB_DM", "layer": 1, "width_mm": 0.3, "x1": 0.0, "y1": 6.0, "x2": 20.0, "y2": 6.0},
        ],
        "via_centers": [
            {"net": "USB_DM", "x": 5.0, "y": 6.0},
            {"net": "USB_DM", "x": 15.0, "y": 6.0},
        ],
    }, rcfg, rules_data={"pairs": [{"name": "USB", "net_p": "USB_DP", "net_n": "USB_DM", "max_skew_mm": 1.0, "max_gap_mm": 1.5, "max_via_diff": 0}]})
    codes_bad = {x["code"] for x in (dp_bad["violations"] + dp_bad["warnings"])}
    dp_ok = prg.check_diff_pairs({
        "unit": "mm",
        "tracks": [
            {"id": "p1", "net": "485A", "layer": 1, "width_mm": 0.3, "x1": 0.0, "y1": 0.0, "x2": 15.0, "y2": 0.0},
            {"id": "n1", "net": "485B", "layer": 1, "width_mm": 0.3, "x1": 0.0, "y1": 0.6, "x2": 15.2, "y2": 0.6},
        ],
        "via_centers": [],
    }, rcfg)
    record("V40B", "差分对审计检出 SKEW/COUPLING_GAP/VIA_ASYMMETRY/WIDTH_MISMATCH；紧耦合等长 485A/485B PASS",
           dp_bad["overall"] == "BLOCK"
           and {"PCB.DIFF.LENGTH_SKEW", "PCB.DIFF.COUPLING_GAP", "PCB.DIFF.VIA_ASYMMETRY", "PCB.DIFF.WIDTH_MISMATCH"} <= codes_bad
           and dp_ok["overall"] == "PASS" and dp_ok["pair_count"] == 1,
           f"bad={codes_bad} ok={dp_ok['overall']}/{dp_ok['pair_count']}")


def test_v041_topo_epad_and_rules_extra():
    import pcb_routing_guard as prg
    rcfg = prg.load_routing_rules()

    # V41A: 紧凑 QFN 中心 EPAD (1.7×1.7mm，四周被更小外围焊盘包围) 按拓扑豁免普通盘中孔告警并记录 epad_via_notes；
    #       孤立 1.7×1.7mm 贴片焊盘打过孔仍正常触发 VIA_IN_SMD_PAD
    qfn_pads = [
        {"x": 10.0, "y": 10.0, "layer": 1, "net": "GND", "width_mm": 1.7, "height_mm": 1.7},
        # 4 个外围小焊盘（上下左右对侧包围）
        {"x": 8.5, "y": 9.8, "layer": 1, "net": "S1", "width_mm": 0.6, "height_mm": 0.2},
        {"x": 8.5, "y": 10.2, "layer": 1, "net": "S2", "width_mm": 0.6, "height_mm": 0.2},
        {"x": 11.5, "y": 9.8, "layer": 1, "net": "S3", "width_mm": 0.6, "height_mm": 0.2},
        {"x": 11.5, "y": 10.2, "layer": 1, "net": "S4", "width_mm": 0.6, "height_mm": 0.2},
        {"x": 10.4, "y": 8.5, "layer": 1, "net": "GND", "width_mm": 0.2, "height_mm": 0.6},
        {"x": 10.0, "y": 11.5, "layer": 1, "net": "S5", "width_mm": 0.2, "height_mm": 0.6},
    ]
    r_qfn = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [
            {"id": "g1", "net": "GND", "layer": 1, "width_mm": 0.15, "x1": 10.4, "y1": 9.7, "x2": 10.4, "y2": 8.5},
        ],
        "pad_centers": qfn_pads,
        "via_centers": [{"net": "GND", "x": 10.4, "y": 9.7, "hole_dia_mm": 0.3}],
    }, rcfg)
    r_iso = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [{"id": "t1", "net": "VIN", "layer": 1, "width_mm": 0.4, "x1": 10.0, "y1": 10.0, "x2": 15.0, "y2": 10.0}],
        "pad_centers": [{"x": 10.0, "y": 10.0, "layer": 1, "net": "VIN", "width_mm": 1.7, "height_mm": 1.7}],
        "via_centers": [{"net": "VIN", "x": 10.0, "y": 10.0, "hole_dia_mm": 0.3}],
    }, rcfg)
    record("V41A", "紧凑 QFN EPAD(1.7mm)按拓扑豁免 VIA_IN_SMD_PAD/PAD_CORNER_EXIT 并记工艺提示；孤立 1.7mm 焊盘仍报警",
           r_qfn["via_in_smd_pad_count"] == 0 and r_qfn["pad_corner_exit_count"] == 0
           and r_qfn["epad_via_info_count"] == 1 and r_iso["via_in_smd_pad_count"] == 1,
           f"qfn_via={r_qfn['via_in_smd_pad_count']} qfn_exit={r_qfn['pad_corner_exit_count']} epad_info={r_qfn['epad_via_info_count']} iso={r_iso['via_in_smd_pad_count']}")

    # V41B: PAD_CORNER_EXIT 输出实测建议直出距离 suggested_axial_exit_mm = pad_half_len + 0.15
    r_sugg = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [{"id": "t1", "net": "ANT", "layer": 1, "width_mm": 0.25, "x1": 10.0, "y1": 10.0, "x2": 13.0, "y2": 13.0}],
        "pad_centers": [{"x": 10.0, "y": 10.0, "layer": 1, "net": "ANT", "width_mm": 3.4, "height_mm": 1.6}],
        "via_centers": [],
    }, rcfg)
    pe = [w for w in r_sugg["warnings"] if w["code"] == "PCB.ROUTE.PAD_CORNER_EXIT"]
    record("V41B", "大焊盘(3.4×1.6mm)拐角斜出报告 suggested_axial_exit_mm=1.85mm",
           len(pe) == 1 and pe[0].get("suggested_axial_exit_mm") == 1.85, str(pe))

    # V41C: rules_check 回读原生 Differential Pair(兼容 differentailPairLenTolerMax)、自定义线宽规则与 Creepage
    cfg_extra = {
        "Physics": {
            "Differential Pair": {
                "RS485_DIFF": {
                    "unit": "mm",
                    "form": {
                        "strokeWidthTables": {"data": {"1": {"minValue": 0.127, "defaultValue": 0.254}}},
                        "diffPairSpacingTables": {"data": {"1": {"minValue": 0.1524}}},
                        "toleranceUnit": "mm",
                        "differentailPairLenTolerMax": 0.254,
                    },
                }
            },
            "Track": {
                "copperThickness1oz": {"unit": "mm", "form": {"data": {"1": {"minValue": 0.127}}}},
                "POWER_NETS": {"unit": "mm", "form": {"data": {"1": {"minValue": 0.5}}}},
            },
        },
        "Spacing": {
            "Creepage Distance": {
                "HV_ISOL": {"unit": "mm", "form": {"creepageDistance": 4.0}},
            }
        },
    }
    enotes = rc.extract_extra_rule_notes(cfg_extra)
    joined = "\n".join(enotes)
    record("V41C", "rules_check 回读工程原生差分对(含0.254mm等长容差)、自定义网络类线宽与爬电距离",
           "RS485_DIFF" in joined and "0.254mm" in joined and "POWER_NETS" in joined and "HV_ISOL(4.000mm)" in joined,
           joined)


def test_v042_review_hardening():
    """v0.39：复查修复回归（计算器补丁/route-path/工程豁免/增量退出码与防污染/Fail-Closed/模板拦截/快照复用+SVG预览）。"""
    import hw_calc as hc
    import pcb_routing_guard as prg
    import schematic_aesthetics_guard as sag
    import pcb_teardrop as ptd
    import chip_guard as cg

    rcfg = prg.load_routing_rules()

    # V42A: hw_calc Buck ILIM<Ipeak BLOCK / LDO 小板超温 WARN / via internal 保守模型 / route-path 零直角 PASS
    r_buck = hc.calc_buck_inductor(24, 5, 1.5, 500, i_lim_max_a=1.2)
    r_ldo = hc.calc_ldo_thermal(12, 3.3, 0.08, 65, 50)  # Tj=95.24(PASS margin=29.76), Tj_small=117.86; 改用 rja=75 -> Tj=102.2(margin 22.8 PASS), Tj_small=128.3>125 -> WARN
    r_ldo_sb = hc.calc_ldo_thermal(12, 3.3, 0.08, 75, 50)
    r_via_ext = hc.calc_via_current(2.0, drill_mm=0.3, barrel_model="external")
    r_via_int = hc.calc_via_current(2.0, drill_mm=0.3, barrel_model="internal")
    r_path = hc.calc_route_path(10, 10, 25, 18, pad_a_exit_mm=0.8, pad_b_exit_mm=0.8, chamfer_mm=1.2)
    path_tracks = [
        {"id": f"rp{i}", "net": "SIG1", "layer": 1, "x1": s[0], "y1": s[1], "x2": s[2], "y2": s[3]}
        for i, s in enumerate(r_path["segments_mm"])
    ]
    r_path_chk = prg.check_routing_angles({"unit": "mm", "tracks": path_tracks}, rcfg)
    record("V42A", "hw_calc Buck 限流 BLOCK / LDO 小板超温 WARN / via internal 保守 / route-path 零直角 PASS",
           r_buck["status"] == "BLOCK" and r_ldo["status"] == "PASS" and r_ldo_sb["status"] == "WARN"
           and r_via_int["recommended_min_vias"] > r_via_ext["recommended_min_vias"]
           and r_path["segment_count"] >= 3 and r_path_chk["overall"] == "PASS",
           f"buck={r_buck['status']} ldo={r_ldo_sb['status']} via={r_via_ext['recommended_min_vias']}/{r_via_int['recommended_min_vias']} path={r_path_chk['overall']}")

    # V42B: --exempt-nets 豁免 RF 任意角/直角但不豁免锐角；--allow-right-angle 降级直角为 WARN
    mixed_data = {
        "unit": "mm",
        "tracks": [
            {"id": "rf1", "net": "RF_ANT", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 4.0, "y2": 2.0},
            {"id": "g1", "net": "GPIO1", "layer": 1, "x1": 10.0, "y1": 0.0, "x2": 15.0, "y2": 0.0},
            {"id": "g2", "net": "GPIO1", "layer": 1, "x1": 15.0, "y1": 0.0, "x2": 15.0, "y2": 5.0},
        ],
    }
    r_ex = prg.check_routing_angles(mixed_data, rcfg, exempt_nets={"RF_ANT"}, allow_right_angle=True)
    acute_ex = prg.check_routing_angles({
        "unit": "mm",
        "tracks": [
            {"id": "a1", "net": "RF_ANT", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 5.0, "y2": 0.0},
            {"id": "a2", "net": "RF_ANT", "layer": 1, "x1": 5.0, "y1": 0.0, "x2": 2.0, "y2": 2.0},
        ],
    }, rcfg, exempt_nets={"RF_ANT"})
    record("V42B", "--exempt-nets 豁免 RF 任意角 + --allow-right-angle 降级直角 WARN；锐角永不豁免",
           r_ex["overall"] == "PASS_WITH_WARN" and r_ex["non_45_angle_count"] == 0
           and r_ex["right_angle_count"] == 1 and acute_ex["overall"] == "BLOCK",
           f"ex={r_ex['overall']} acute={acute_ex['overall']}")

    # V42C: 增量模式零新增 BLOCK 退出 0 + --only-nets 不污染 --json-out 全板基线
    hist_pcb = {
        "unit": "mm",
        "tracks": [
            {"id": "h1", "net": "OLD_NET", "layer": 1, "x1": 0.0, "y1": 0.0, "x2": 5.0, "y2": 0.0},
            {"id": "h2", "net": "OLD_NET", "layer": 1, "x1": 5.0, "y1": 0.0, "x2": 5.0, "y2": 5.0},
            {"id": "n1", "net": "NEW_NET", "layer": 1, "x1": 20.0, "y1": 0.0, "x2": 25.0, "y2": 0.0},
        ],
    }
    hist_sch = {
        "page": "P1", "sheet_bbox": [0, 0, 500, 500],
        "components": [{"id": "p1", "ref": "R1", "x": 100, "y": 100, "bbox": [90, 90, 110, 110]}],
        "netflags": [], "texts": [],
        "wires": [{"id": "w1", "net": "N1", "segments": [[110, 100, 150, 120]]}],
    }
    with tempfile.TemporaryDirectory() as td:
        p_in = Path(td) / "pcb.json"
        p_base = Path(td) / "base.json"
        p_out = Path(td) / "next.json"
        p_in.write_text(json.dumps(hist_pcb), encoding="utf-8")
        p_base.write_text(json.dumps(prg.check_routing_angles(hist_pcb, rcfg)), encoding="utf-8")
        c_pcb_d, o_pcb_d = _cap(prg.main, ["check-routing", "--input", str(p_in), "--only-nets", "NEW_NET", "--baseline", str(p_base), "--json-out", str(p_out)])
        saved_full = json.loads(p_out.read_text(encoding="utf-8"))
        s_in = Path(td) / "sch.json"
        s_base = Path(td) / "sbase.json"
        s_in.write_text(json.dumps(hist_sch), encoding="utf-8")
        s_base.write_text(json.dumps(sag.audit_aesthetics(hist_sch)), encoding="utf-8")
        c_sch_d, o_sch_d = _cap(sag.main, ["--input", str(s_in), "--baseline", str(s_base)])
    record("V42C", "增量零新增 BLOCK 统一退 0(提示 HISTORICAL_BLOCK) 且 --only-nets 不污染全板 --json-out",
           c_pcb_d == 0 and "HISTORICAL_BLOCK=1" in o_pcb_d and len(saved_full["violations"]) == 1
           and c_sch_d == 0 and "HISTORICAL_BLOCK=1" in o_sch_d,
           f"pcb=({c_pcb_d},{o_pcb_d[:80]}) sch=({c_sch_d},{o_sch_d[:80]}) full_v={len(saved_full['violations'])}")

    # V42D: schematic_aesthetics_guard 在线空页与全无 BBox Fail-Closed 拒绝假 PASS
    live_empty = {"source": "live", "page": "P1", "components": [], "netflags": [], "texts": [], "wires": []}
    live_nobbox = {"source": "live", "page": "P1", "components": [{"id": "p1", "ref": "U1", "bbox": None}], "netflags": [], "texts": [], "wires": []}
    with tempfile.TemporaryDirectory() as td:
        f1, f2 = Path(td) / "e.json", Path(td) / "nb.json"
        f1.write_text(json.dumps(live_empty), encoding="utf-8")
        f2.write_text(json.dumps(live_nobbox), encoding="utf-8")
        c1, _ = _cap(sag.main, ["--input", str(f1)])
        c2, _ = _cap(sag.main, ["--input", str(f2)])
    ok_cov = sag.audit_aesthetics(hist_sch).get("coverage", {}).get("components_with_bbox") == 1
    record("V42D", "原理图守卫在线空页/无 BBox 按 Fail-Closed 返回 BLOCKED(2) 且输出 coverage",
           c1 == 2 and c2 == 2 and ok_cov, f"c1={c1} c2={c2} cov={ok_cov}")

    # V42E: _example_only 模板拦截 + check-placement metric 透明防静默退化
    ex_place = json.loads((ROOT / "assets" / "placement-rules.template.json").read_text(encoding="utf-8"))
    ex_power = json.loads((ROOT / "assets" / "power-widths.template.json").read_text(encoding="utf-8"))
    blocked_tpl = 0
    for fn, args in (
        (prg.check_placement_constraints, ({"unit": "mm", "components": [{"ref": "C1", "x": 0, "y": 0}, {"ref": "U1", "x": 1, "y": 0}]}, ex_place)),
        (prg.check_power_widths, ({"unit": "mm", "tracks": [{"net": "VIN", "layer": 1, "width_mm": 0.6, "x1": 0, "y1": 0, "x2": 5, "y2": 0}]}, ex_power, rcfg)),
    ):
        try:
            fn(*args)
        except ValueError as e:
            if "_example_only" in str(e):
                blocked_tpl += 1
    strict_metric_err = False
    try:
        prg.check_placement_constraints(
            {"unit": "mm", "components": [{"ref": "C1", "x": 0, "y": 0}, {"ref": "U1", "x": 1, "y": 0}]},
            {"rules": [{"id": "R1", "type": "near", "ref_a": "C1", "ref_b": "U1", "max_mm": 3.0, "metric": "bbox_edge"}]},
        )
    except ValueError:
        strict_metric_err = True
    fb_rep = prg.check_placement_constraints(
        {"unit": "mm", "components": [{"ref": "C1", "x": 0, "y": 0}, {"ref": "U1", "x": 1, "y": 0}]},
        {"rules": [{"id": "R1", "type": "near", "ref_a": "C1", "ref_b": "U1", "max_mm": 3.0}]},
    )
    record("V42E", "拦截未修改示例模板(_example_only=true) 且 check-placement 明确 metric 缺框/退化提示",
           blocked_tpl == 2 and strict_metric_err and bool(fb_rep.get("metric_fallback_warnings")),
           f"tpl={blocked_tpl} strict={strict_metric_err} fb={fb_rep.get('metric_fallback_warnings')}")

    # V42F: 差分对自动配对排除 LED_P/N、BAT_P/N、KEY_P/N 误配
    auto_pairs = prg._auto_detect_diff_pairs(["LED_P", "LED_N", "BAT_P", "BAT_N", "KEY_P", "KEY_N", "USB_DP", "USB_DM"])
    record("V42F", "差分对自动识别排除 LED/BAT/KEY 非差分前后缀，仅命中 USB_DP/USB_DM",
           len(auto_pairs) == 1 and auto_pairs[0]["net_p"] == "USB_DP", str(auto_pairs))

    # V42G: 统一全板快照同时驱动 verify-holes/check-routing/pcb_teardrop(防重复叠加+NaN拦截) 与 render-svg
    full_snap = {
        "schema_version": 1, "snapshot_kind": "full_board", "unit": "pcb_mil", "complete_topology": True,
        "holes": [{"id": "h1", "kind": "hole", "net": "", "x": 0.0, "y": 0.0, "hole_dia_mil": 120.0, "outer_dia_mil": None, "locked": True}],
        "components": [{"ref": "U1", "x": 200.0, "y": 200.0, "bbox": [150.0, 150.0, 250.0, 250.0], "layer": 1}],
        "tracks": [{"id": "l1", "net": "SDA", "layer": 1, "width_mil": 8.0, "x1": 200.0, "y1": 200.0, "x2": 400.0, "y2": 200.0}],
        "lines": [{"id": "l1", "net": "SDA", "layer": 1, "w": 8.0, "x1": 200.0, "y1": 200.0, "x2": 400.0, "y2": 200.0}],
        "polylines": [],
        "pad_centers": [{"net": "SDA", "layer": 1, "x": 200.0, "y": 200.0, "width_mil": 30.0, "height_mil": 30.0, "is_th": False}],
        "pads": [{"id": "p1", "net": "SDA", "layer": 1, "x": 200.0, "y": 200.0, "w": 30.0, "h": 30.0, "rotation": 0, "shape": "RECT", "hole": 0.0, "is_th": False}],
        "via_centers": [], "vias": [], "arc_endpoints": [], "pours": [],
        "fill_centers": [{"net": "SDA", "layer": 1, "x": 200.0, "y": 200.0}],
        "regions": [],
    }
    td_dedup = ptd.plan_teardrops(full_snap, ptd.load_teardrop_rules())
    nan_blocked = False
    try:
        ptd.plan_teardrops({"lines": [{"id": "l1", "net": "SDA", "layer": 1, "w": 8.0, "x1": float("nan"), "y1": 0, "x2": 10, "y2": 0}], "pads": []}, ptd.load_teardrop_rules())
    except ValueError:
        nan_blocked = True
    svg_txt = prg.render_board_svg(full_snap)
    record("V42G", "全板快照驱动泪滴防重复叠加/NaN Fail-Closed 与纯标准库 render-svg 离线分层预览",
           td_dedup["planned_count"] == 0 and td_dedup["skipped_existing_count"] == 1
           and nan_blocked and "<svg " in svg_txt and 'id="tracks"' in svg_txt and "U1" in svg_txt,
           f"dedup={td_dedup['skipped_existing_count']} nan={nan_blocked} svg_len={len(svg_txt)}")

    # V42H: chip_guard export-placement --allow-empty 支持空约束输出
    empty_pl = cg.export_placement_rules({"schema_version": 1, "chips": [{"ref": "U1", "mpn": "STM32", "package": "LQFP48"}]}, allow_empty=True)
    record("V42H", "chip_guard export-placement --allow-empty 安全输出空规则列表不报错",
           empty_pl == {"schema_version": 1, "rules": []}, str(empty_pl))


def test_v043_schematic_zoning():
    import schematic_aesthetics_guard as sag
    cfg = sag.load_aesthetics_rules()

    # V43A: 模块框互重叠(BLOCK)、窄通道(WARN)、切器件(WARN)、多器件缺框(WARN) 及合规分区(PASS)
    bad_frames = {
        "page": "Z1", "sheet_bbox": [0, 0, 1200, 850],
        "components": [
            {"ref": "U1", "bbox": [100, 500, 180, 580]},
            {"ref": "U2", "bbox": [370, 500, 430, 560]},  # straddles R2 left border at x=400
        ],
        "netflags": [], "texts": [], "wires": [],
        "rects": [
            {"id": "R1", "bbox": [50, 450, 300, 750]},
            {"id": "R1_ov", "bbox": [250, 450, 360, 750]},   # overlaps R1 -> BLOCK
            {"id": "R2", "bbox": [400, 450, 650, 750]},      # cuts U2 -> WARN
            {"id": "R3", "bbox": [660, 450, 900, 750]},      # gap=10 < 20 from R2 -> WARN
            {"id": "R3_sub", "bbox": [680, 470, 880, 700]},  # nested inside R3 -> allowed
        ],
    }
    r_bad = sag.audit_aesthetics(bad_frames, cfg)
    bad_codes = {x["code"] for x in r_bad["issues"]}
    no_frames = {
        "page": "Z2", "sheet_bbox": [0, 0, 1200, 850],
        "components": [{"ref": f"R{i}", "bbox": [60 + (i % 6) * 80, 500 - (i // 6) * 80, 90 + (i % 6) * 80, 530 - (i // 6) * 80]} for i in range(12)],
        "netflags": [], "texts": [], "wires": [], "rects": [],
    }
    r_miss = sag.audit_aesthetics(no_frames, cfg)
    miss_codes = {x["code"] for x in r_miss["issues"]}
    good_frames = {
        "page": "Z3", "sheet_bbox": [0, 0, 1200, 850],
        "components": [
            {"ref": "U1", "bbox": [100, 520, 180, 600]},
            {"ref": "U2", "bbox": [500, 520, 580, 600]},
        ],
        "netflags": [], "texts": [], "wires": [],
        "rects": [
            {"id": "PWR", "bbox": [50, 460, 380, 760]},
            {"id": "RS485", "bbox": [440, 460, 800, 760]},
        ],
    }
    r_good = sag.audit_aesthetics(good_frames, cfg)
    record("V43A", "原理图模块框守卫：拦重叠(BLOCK)/切器件/窄通道/多器件缺框(WARN)，合规分区(含合法嵌套) PASS",
           r_bad["overall"] == "BLOCK"
           and {"SCH.AESTH.FRAME_OVERLAP", "SCH.AESTH.FRAME_CUTS_PART", "SCH.AESTH.FRAME_GAP_NARROW"} <= bad_codes
           and "SCH.AESTH.MISSING_MODULE_FRAMES" in miss_codes
           and r_good["overall"] == "PASS" and r_good["counts"]["module_frames"] == 2,
           f"bad={sorted(bad_codes)} miss={sorted(miss_codes)} good={r_good['overall']}")

    # V43B: known-pitfalls 收录 SC-10/SC-11 且附实测 evidence，SC-01 对齐画布 modify
    kp = json.loads((ROOT / "data" / "known-pitfalls.json").read_text(encoding="utf-8"))
    by_id = {p["id"]: p for p in kp.get("pitfalls", [])}
    record("V43B", "known-pitfalls.json 收录 SC-10/SC-11 且附实测 evidence，SC-01 对齐画布 modify",
           all(k in by_id and by_id[k].get("evidence") and by_id[k].get("countermeasure") for k in ("SC-10", "SC-11"))
           and "modify" in by_id.get("SC-01", {}).get("countermeasure", ""),
           f"ids={sorted(k for k in ('SC-01','SC-10','SC-11') if k in by_id)}")

    # V43C: 元器件可见位号/参数值 0° 统一朝向与零遮挡守卫（互压/压本体/压导线）
    bad_attrs = {
        "page": "A1", "sheet_bbox": [0, 0, 1200, 850],
        "components": [{"ref": "R1", "bbox": [100, 500, 140, 520]}, {"ref": "R2", "bbox": [200, 500, 240, 520]}],
        "netflags": [], "texts": [],
        "wires": [{"id": "W1", "net": "SIG", "segments": [[140, 510, 200, 510]]}],
        "comp_attrs": [
            {"id": "a1", "ref": "R1", "key": "Designator", "rotation": 90, "bbox": [100, 525, 112, 533]},
            {"id": "a2", "ref": "R1", "key": "Name", "rotation": 0, "bbox": [104, 525, 124, 533]},   # overlaps a1
            {"id": "a3", "ref": "R2", "key": "Designator", "rotation": 0, "bbox": [160, 506, 175, 514]}, # hits W1
            {"id": "a4", "ref": "R2", "key": "Name", "rotation": 0, "bbox": [205, 504, 230, 512]},      # hits R2 body
        ],
    }
    ra_bad = sag.audit_aesthetics(bad_attrs, cfg)
    ra_codes = {x["code"] for x in ra_bad["issues"]}
    good_attrs = {
        "page": "A2", "sheet_bbox": [0, 0, 1200, 850],
        "components": [{"ref": "R1", "bbox": [100, 500, 140, 520]}],
        "netflags": [], "texts": [], "wires": [],
        "comp_attrs": [
            {"id": "g1", "ref": "R1", "key": "Designator", "rotation": 0, "bbox": [100, 535, 112, 543]},
            {"id": "g2", "ref": "R1", "key": "Name", "rotation": 0, "bbox": [100, 525, 120, 533]},
        ],
    }
    ra_good = sag.audit_aesthetics(good_attrs, cfg)
    record("V43C", "元器件标识守卫：拦非0°朝向(ATTR_ORIENTATION)及互压/压本体/压导线(ATTR_OVERLAP)，合规 PASS",
           {"SCH.AESTH.ATTR_ORIENTATION", "SCH.AESTH.ATTR_OVERLAP"} <= ra_codes
           and sum(1 for x in ra_bad["issues"] if x["code"] == "SCH.AESTH.ATTR_OVERLAP") >= 3
           and ra_good["overall"] == "PASS" and ra_good["counts"]["comp_attrs"] == 2,
           f"bad={sorted(ra_codes)} good={ra_good['overall']}")

    # V43D: 网络标签 0° 统一朝向(NETLABEL_ORIENTATION)、标识压文本/网络旗/模块框边 + 连接器缺标注(CONNECTOR_UNLABELED)
    bad_ext = {
        "page": "A3", "sheet_bbox": [0, 0, 1200, 850],
        "components": [{"ref": "CN1", "bbox": [100, 500, 140, 560]}, {"ref": "R1", "bbox": [200, 500, 240, 520]}],
        "netflags": [{"id": "nf1", "net": "GND", "x": 300, "y": 500, "bbox": [290, 480, 310, 495]}],
        "texts": [{"id": "t1", "content": "1. 接口区", "rotation": 0, "bbox": [80, 620, 160, 636]}],
        "wires": [],
        "rects": [{"id": "F1", "bbox": [70, 450, 350, 650]}],
        "comp_attrs": [
            {"id": "ca1", "ref": "R1", "key": "Designator", "rotation": 0, "bbox": [100, 622, 120, 630]}, # overlaps t1
            {"id": "ca2", "ref": "R1", "key": "Name", "rotation": 0, "bbox": [295, 484, 315, 492]},       # overlaps nf1
            {"id": "ca3", "ref": "CN1", "key": "Name", "rotation": 0, "bbox": [340, 520, 370, 528]},      # cuts F1 border
        ],
        "net_attrs": [{"id": "na1", "kind": "wire", "val": "SYS_3V3", "rotation": 90}],
    }
    re_bad = sag.audit_aesthetics(bad_ext, cfg)
    re_codes = {x["code"] for x in re_bad["issues"]}
    good_ext = {
        "page": "A4", "sheet_bbox": [0, 0, 1200, 850],
        "components": [{"ref": "CN1", "bbox": [100, 500, 140, 560]}],
        "netflags": [],
        "texts": [{"id": "t1", "content": "CN1 SWD 烧录接口 (HC-1.25-5A)", "rotation": 0, "bbox": [90, 460, 240, 470]}],
        "wires": [],
        "rects": [{"id": "F1", "bbox": [70, 440, 350, 650]}],
        "comp_attrs": [{"id": "ga1", "ref": "CN1", "key": "Designator", "rotation": 0, "bbox": [100, 565, 120, 573]}],
        "net_attrs": [{"id": "gna1", "kind": "wire", "val": "SYS_3V3", "rotation": 0}],
    }
    re_good = sag.audit_aesthetics(good_ext, cfg)
    record("V43D", "扩展守卫：拦非0°网标(NETLABEL_ORIENTATION)/标识压文本旗框边/缺连接器标注(CONNECTOR_UNLABELED)，合规 PASS",
           {"SCH.AESTH.NETLABEL_ORIENTATION", "SCH.AESTH.ATTR_OVERLAP", "SCH.AESTH.CONNECTOR_UNLABELED"} <= re_codes
           and sum(1 for x in re_bad["issues"] if x["code"] == "SCH.AESTH.ATTR_OVERLAP") >= 3
           and re_good["overall"] == "PASS",
           f"bad={sorted(re_codes)} good={re_good['overall']}")


# ───────────────────────── V44: PCB 丝印位号朝向与连接器引脚标注守卫 ─────────────────────────
def test_v044_pcb_silkscreen():
    import pcb_routing_guard as prg

    silk_cfg = prg.load_silkscreen_rules()
    bad_snap = {
        "components": [{"ref": "CN1", "x": 100, "y": -100}, {"ref": "R1", "x": 300, "y": -100}],
        "pad_centers": [{"net": "GND", "x": 300, "y": -100, "layer": 1, "is_th": False, "width_mil": 40, "height_mil": 40, "rotation": 0}],
        "silk_attrs": [
            {"id": "a1", "val": "R1", "layer": 3, "rotation": 90, "font_size_mil": 20, "line_width_mil": 4, "bbox": [290, -110, 320, -90]},
            {"id": "a2", "val": "CN1", "layer": 3, "rotation": 0, "font_size_mil": 36, "line_width_mil": 6, "bbox": [300, -108, 340, -92]},
        ],
        "silk_strings": [],
    }
    rep_bad = prg.check_silkscreen(bad_snap, silk_cfg)
    bad_codes = set(rep_bad["by_code"].keys())
    want_codes = {
        "PCB.SILK.DESIGNATOR_ORIENTATION",
        "PCB.SILK.LINE_WIDTH_THIN",
        "PCB.SILK.FONT_TOO_SMALL",
        "PCB.SILK.OVERLAP_TEXT",
        "PCB.SILK.OVERLAP_PAD",
        "PCB.SILK.CONNECTOR_UNLABELED",
    }
    good_snap = {
        "components": [{"ref": "CN1", "x": 100, "y": -100}, {"ref": "R1", "x": 300, "y": -100}],
        "pad_centers": [{"net": "GND", "x": 300, "y": -100, "layer": 1, "is_th": False, "width_mil": 40, "height_mil": 40, "rotation": 0}],
        "silk_attrs": [
            {"id": "g1", "val": "R1", "layer": 3, "rotation": -1e-14, "font_size_mil": 36, "line_width_mil": 6, "bbox": [280, -60, 320, -24]},
            {"id": "g2", "val": "CN1", "layer": 3, "rotation": 0, "font_size_mil": 36, "line_width_mil": 6, "bbox": [80, -60, 140, -24]},
        ],
        "silk_strings": [
            {"id": "p1", "text": "1", "layer": 3, "rotation": 0, "font_size_mil": 28, "line_width_mil": 6, "bbox": [80, -140, 96, -112]},
            {"id": "p2", "text": "2", "layer": 3, "rotation": 0, "font_size_mil": 28, "line_width_mil": 6, "bbox": [130, -140, 146, -112]},
            {"id": "s1", "text": "1:GND 2:RST", "layer": 3, "rotation": 0, "font_size_mil": 30, "line_width_mil": 6, "bbox": [80, -180, 240, -150]},
        ],
    }
    rep_good = prg.check_silkscreen(good_snap, silk_cfg)
    orphan_snap = dict(good_snap, silk_strings=[
        {"id": "p1", "text": "1", "layer": 3, "rotation": 0, "font_size_mil": 28, "line_width_mil": 6, "bbox": [80, -140, 96, -112]},
        {"id": "s1", "text": "1:GND 2:RST 3:SWD", "layer": 3, "rotation": 0, "font_size_mil": 30, "line_width_mil": 6, "bbox": [80, -180, 280, -150]},
    ])
    rep_orphan = prg.check_silkscreen(orphan_snap, silk_cfg)
    record("V44A", "PCB 丝印守卫：拦非0°位号/细线宽/过小字高/互压/压焊盘/连接器无丝印/孤儿编号图例，合规 PASS",
           want_codes <= bad_codes
           and "PCB.SILK.LEGEND_PIN_NUM_MISSING" in rep_orphan["by_code"]
           and rep_good["overall"] == "PASS" and rep_good["warning_count"] == 0,
           f"missing={sorted(want_codes - bad_codes)} orphan={rep_orphan['by_code']} good={rep_good['overall']}")


def test_v045_schematic_ergonomics():
    import schematic_aesthetics_guard as sag
    import hw_calc as hc
    import sch_snapshot as ss

    # V45A: 范围连接器标注 CN1~CN8 免误报 + ATTR_OVERLAP 带 key/bbox
    cfg = sag.load_aesthetics_rules()
    page = {
        "page": "IO_test",
        "check_connectors": True,
        "components": [
            {"id": f"c{i}", "ref": f"CN{i}", "bbox": [100 + i * 60, 100, 130 + i * 60, 130]} for i in range(1, 9)
        ],
        "texts": [{"id": "t1", "content": "CN1~CN8 触点端子: 1=NC 2=COM 3=NO", "rotation": 0, "bbox": [100, 50, 350, 70]}],
        "wires": [{"id": "w1", "net": "N1", "segments": [[100, 200, 200, 200]]}],
        "rects": [{"id": "f1", "bbox": [80, 40, 620, 250]}],
        "comp_attrs": [{"id": "a1", "ref": "CN1", "key": "Designator", "rotation": 0, "bbox": [110, 195, 140, 205]}],
    }
    rep = sag.audit_aesthetics(page, cfg)
    codes = [it["code"] for it in rep["issues"]]
    attr_ov = [it for it in rep["issues"] if it["code"] == "SCH.AESTH.ATTR_OVERLAP"]
    record("V45A", "原理图守卫支持 CN1~CN8 范围标注免误报，且 ATTR_OVERLAP 输出 key/bbox",
           "SCH.AESTH.CONNECTOR_UNLABELED" not in codes
           and len(attr_ov) == 1 and attr_ov[0].get("key") == "Designator" and isinstance(attr_ov[0].get("bbox"), list),
           f"codes={codes} attr_ov={attr_ov}")

    # V45B: hw_calc mov-check 与 pptc-chain
    mov_bad = hc.calc_mov_check(220, 210, tol_pct=10, mov_v1ma_min_v=300, interlock=True)
    mov_ok = hc.calc_mov_check(220, 300, tol_pct=10, mov_v1ma_min_v=423, interlock=False)
    pptc_bad = hc.calc_pptc_chain(0.35, 0.05, pptc_itrip_a=0.15, tamb_c=60, diode_if_a=0.1)
    pptc_diode_bad = hc.calc_pptc_chain(0.35, 1.0, pptc_itrip_a=1.8, tamb_c=60, diode_if_a=1.0)
    pptc_ok = hc.calc_pptc_chain(0.35, 1.0, pptc_itrip_a=1.8, tamb_c=60, diode_if_a=3.0)
    record("V45B", "hw_calc mov-check(210VAC误用220VAC拦BLOCK/300VAC PASS) 与 pptc-chain(高温跳闸与IF<=Itrip拦BLOCK)",
           mov_bad["status"] == "BLOCK" and mov_ok["status"] == "PASS"
           and pptc_bad["status"] == "BLOCK" and pptc_diode_bad["status"] == "BLOCK" and pptc_ok["status"] == "PASS",
           f"mov=({mov_bad['status']},{mov_ok['status']}) pptc=({pptc_bad['status']},{pptc_diode_bad['status']},{pptc_ok['status']})")

    # V45C: sch_snapshot.summarize_snapshot 识别幽灵器件与缺封装
    fake_raw = {
        "schematic": {"name": "Sch1", "uuid": "u1", "board": "B1"},
        "pages": [{"name": "P1", "uuid": "p1", "partCount": 2, "parts": [], "ghostParts": [{"id": "g1", "designator": "RJ1", "mpn": "OLD", "bom": False, "pcb": False}]}],
        "netlist": json.dumps({"components": {
            "gge1": {"props": {"Designator": "R1", "FootprintName": "R0603"}, "pinInfoMap": {"1": {"net": "5V", "name": "1"}}},
            "gge2": {"props": {"Designator": "U1", "FootprintName": ""}, "pinInfoMap": {"1": {"net": "5V", "name": "VCC"}}},
        }}),
        "erc": [{"type": "error", "rule": "PORTNEEDTITLE"}, {"type": "warn", "rule": "ATTRMATCHCODE"}],
    }
    snap = ss.summarize_snapshot(fake_raw)
    record("V45C", "sch_snapshot 正确汇总幽灵器件、缺封装、网表与三参 ERC",
           snap["missing_footprints"] == ["U1"] and len(snap["ghost_parts"]) == 1
           and snap["erc_errors"] == 1 and snap["erc_warnings"] == 1 and "5V" in snap["nets"],
           f"snap={snap}")

    # V45D: known-pitfalls 收录 SC-12..15 且带实测 evidence
    kp = json.loads((ROOT / "data" / "known-pitfalls.json").read_text(encoding="utf-8"))
    by_id = {p["id"]: p for p in kp.get("pitfalls", [])}
    record("V45D", "known-pitfalls.json 收录 SC-12..15 且均含实测 evidence",
           all(k in by_id and by_id[k].get("evidence") for k in ("SC-12", "SC-13", "SC-14", "SC-15")),
           f"keys={sorted(k for k in by_id if k.startswith('SC-'))}")

    # V45E: 空网络旗与空/悬空独立网络标签硬阻断(BLOCK)，合法连线网络标签 PASS
    bad_nl = {
        "page": "NL_bad",
        "wires": [{"id": "w1", "net": "N1", "segments": [[100, 100, 200, 100]]}],
        "netflags": [{"id": "nf_empty", "net": "", "name": "", "x": 100, "y": 100, "rotation": 0, "bbox": [95, 100, 105, 120]}],
        "netlabels": [
            {"id": "nl_empty", "val": "", "x": 150, "y": 100},
            {"id": "nl_orphan", "val": "PB2", "x": 470, "y": 635},
            {"id": "nl_ok", "val": "N1", "x": 150, "y": 100},
        ],
    }
    rep_bad_nl = sag.audit_aesthetics(bad_nl, cfg)
    nl_blocks = [it for it in rep_bad_nl["issues"] if it["code"] == "SCH.AESTH.EMPTY_OR_ORPHAN_NETLABEL" and it["severity"] == "BLOCK"]
    good_nl = {
        "page": "NL_ok",
        "wires": [{"id": "w1", "net": "N1", "segments": [[100, 100, 200, 100]]}],
        "netlabels": [{"id": "nl_ok", "val": "N1", "x": 150, "y": 100}],
    }
    rep_good_nl = sag.audit_aesthetics(good_nl, cfg)
    record("V45E", "空网络旗与空/悬空孤立网络标签均触发 EMPTY_OR_ORPHAN_NETLABEL BLOCK，正常在线标签 PASS",
           len(nl_blocks) == 3 and rep_bad_nl["overall"] == "BLOCK" and rep_good_nl["overall"] == "PASS",
           f"nl_blocks={len(nl_blocks)} bad={rep_bad_nl['overall']} good={rep_good_nl['overall']}")


# ───────────────────────── V46: 资深硬件工程师 SOP 与硬守卫（防重叠 / 禁自动布线 / P1 速查卡 / 七维 audit-all） ─────────────────────────
def test_v046_senior_hw_sop_and_hard_guards():
    import copy
    import cli_client as cc
    import pcb_routing_guard as prg
    import rules_check as rc

    pcfg = prg.load_placement_rules()

    # V46A: 同层器件全包络/焊盘重叠触发 BLOCK，异层重叠不误报且 PASS
    ov_bad = {
        "unit": "mm",
        "components": [
            {"ref": "U1", "layer": 1, "x": 10, "y": 10, "bbox": [8, 8, 12, 12], "pad_bbox": [8.5, 8.5, 11.5, 11.5]},
            {"ref": "R1", "layer": 1, "x": 11, "y": 10, "bbox": [10.5, 9, 13, 11], "pad_bbox": [10.8, 9.2, 12.8, 10.8]},
            {"ref": "C1", "layer": 2, "x": 10, "y": 10, "bbox": [9, 9, 11, 11], "pad_bbox": [9.2, 9.2, 10.8, 10.8]},
        ],
    }
    ov_ok = {
        "unit": "mm",
        "components": [
            {"ref": "U1", "layer": 1, "x": 10, "y": 10, "bbox": [8, 8, 12, 12], "pad_bbox": [8.5, 8.5, 11.5, 11.5]},
            {"ref": "R1", "layer": 1, "x": 16, "y": 10, "bbox": [14, 9, 18, 11], "pad_bbox": [14.2, 9.2, 17.8, 10.8]},
            {"ref": "C1", "layer": 2, "x": 10, "y": 10, "bbox": [9, 9, 11, 11], "pad_bbox": [9.2, 9.2, 10.8, 10.8]},
        ],
    }
    rep_ov_bad = prg.check_component_overlaps(ov_bad, pcfg)
    rep_ov_ok = prg.check_component_overlaps(ov_ok, pcfg)
    record("V46A", "同层器件全包络/焊盘重叠触发 PCB.PLACE.COMPONENT_OVERLAP BLOCK，异层不误报且分离 PASS",
           rep_ov_bad["overall"] == "BLOCK" and rep_ov_bad["overlap_count"] == 1 and rep_ov_bad["pad_overlap_count"] == 1
           and rep_ov_bad["violations"][0]["code"] == "PCB.PLACE.COMPONENT_OVERLAP"
           and rep_ov_ok["overall"] == "PASS" and rep_ov_ok["overlap_count"] == 0,
           f"bad={rep_ov_bad['overall']}/{rep_ov_bad['overlap_count']} ok={rep_ov_ok['overall']}")

    # V46B: 过紧净距 WARN + 圆板/矩板越界 BLOCK 与近板边 WARN
    circle_edge = {
        "unit": "mm",
        "board_circle": {"cx": 0, "cy": 0, "r": 10},
        "components": [
            {"ref": "R1", "layer": 1, "x": 0, "y": 0, "bbox": [-1, -1, 1, 1]},
            {"ref": "R2", "layer": 1, "x": 2, "y": 0, "bbox": [1.05, -1, 3, 1]},  # 净距 0.05mm < warn
            {"ref": "U2", "layer": 1, "x": 9, "y": 0, "bbox": [8, -1, 10.8, 1]},  # 超出圆板 r=10
        ],
    }
    rect_near = {
        "unit": "mm",
        "board_bbox": [0, 0, 20, 20],
        "components": [
            {"ref": "J1", "layer": 1, "x": 1, "y": 10, "bbox": [0.1, 8, 2, 12]},  # 距板边 0.1mm < edge_warn
        ],
    }
    rep_cir = prg.check_component_overlaps(circle_edge, pcfg)
    rep_rec = prg.check_component_overlaps(rect_near, pcfg)
    cir_vcodes = {v["code"] for v in rep_cir["violations"]}
    cir_wcodes = {w["code"] for w in rep_cir["warnings"]}
    rec_wcodes = {w["code"] for w in rep_rec["warnings"]}
    record("V46B", "过紧净距触发 TIGHT_CLEARANCE WARN；圆板越界触发 OUT_OF_BOARD BLOCK；矩板近板边触发 NEAR_BOARD_EDGE WARN",
           rep_cir["overall"] == "BLOCK" and "PCB.PLACE.OUT_OF_BOARD" in cir_vcodes
           and "PCB.PLACE.TIGHT_CLEARANCE" in cir_wcodes
           and rep_rec["overall"] == "PASS_WITH_WARN" and "PCB.PLACE.NEAR_BOARD_EDGE" in rec_wcodes,
           f"cir_v={cir_vcodes} cir_w={cir_wcodes} rec_w={rec_wcodes}")

    # V46C: CLI check-overlaps 与无 --rules 的 check-placement 离线拦截(1)/放行(0)
    with tempfile.TemporaryDirectory() as td:
        p_bad = Path(td) / "bad.json"
        p_ok = Path(td) / "ok.json"
        p_bad.write_text(json.dumps(ov_bad), encoding="utf-8")
        p_ok.write_text(json.dumps(ov_ok), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            c_ov_bad = prg.main(["check-overlaps", "--input", str(p_bad)])
            c_ov_ok = prg.main(["check-overlaps", "--input", str(p_ok)])
            c_pl_bad = prg.main(["check-placement", "--input", str(p_bad)])
            c_pl_ok = prg.main(["check-placement", "--input", str(p_ok)])
    record("V46C", "CLI check-overlaps 与省略 --rules 的 check-placement 离线拦截(1)/放行(0)",
           c_ov_bad == 1 and c_ov_ok == 0 and c_pl_bad == 1 and c_pl_ok == 0,
           f"codes={(c_ov_bad, c_ov_ok, c_pl_bad, c_pl_ok)}")

    # V46D: cli_client.guard 永久红线拦截 autoRouting 与 startAutoRouting（含 PC-09）
    err_auto, err_start, err_manual = None, None, None
    try:
        cc.guard("await eda.pcb_Document.autoRouting({ mode: 'all' });")
    except Exception as e:
        err_auto = str(e)
    try:
        cc.guard("await eda.pcb_Document.startAutoRouting();")
    except Exception as e:
        err_start = str(e)
    try:
        cc.guard("await eda.pcb_PrimitiveLine.create('3V3', 1, 0, 0, 100, 0, 10);")
    except Exception as e:
        err_manual = str(e)
    record("V46D", "cli_client.guard 永久硬红线拦截 autoRouting / startAutoRouting（含 PC-09），手动布线放行",
           bool(err_auto and "PC-09" in err_auto) and bool(err_start and "PC-09" in err_start) and err_manual is None,
           f"auto={err_auto!r} start={err_start!r} manual={err_manual!r}")

    # V46E: rules_check.extract_routing_constraints 提取最严铜间距、差分对等长容差与已定义差分对
    cfg_2l, _ = rc.load_config(preset="JLCPCB Capability(Two Layers Board)")
    rcard = rc.extract_routing_constraints(
        cfg_2l, 1,
        diff_pairs=[{"name": "RS485", "positiveNet": "485A", "negativeNet": "485B"}],
    )
    rendered = rc.render_routing_constraints(rcard)
    record("V46E", "rules_check.extract_routing_constraints 提取最小线宽/最严铜间距/过孔/差分对，速查卡正常渲染",
           rcard["min_track_width_mm"] == 0.127
           and rcard["strictest_copper_clearance_mm"] is not None and rcard["strictest_copper_clearance_mm"] >= 0.102
           and rcard["via"].get("min_drill_mm") == 0.3
           and len(rcard["defined_diff_pairs"]) == 1 and rcard["defined_diff_pairs"][0]["name"] == "RS485"
           and "P3 布线硬约束速查卡" in rendered and "RS485(485A/485B)" in rendered,
           f"rcard={rcard}")

    # V46F: rules_check CLI --json-out 写出 routing_constraints + 默认拒绝覆盖(2) + --overwrite 放行(0)
    with tempfile.TemporaryDirectory() as td:
        proc_p = Path(td) / "process.json"
        out_p = Path(td) / "constraints.json"
        proc_p.write_text(json.dumps({"layers": 2, "copper_oz": 1}), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            c1 = rc.main(["--preset", "JLCPCB Capability(Two Layers Board)", "--process", str(proc_p), "--json-out", str(out_p)])
            c2 = rc.main(["--preset", "JLCPCB Capability(Two Layers Board)", "--process", str(proc_p), "--json-out", str(out_p)])
            c3 = rc.main(["--preset", "JLCPCB Capability(Two Layers Board)", "--process", str(proc_p), "--json-out", str(out_p), "--overwrite"])
        saved = json.loads(out_p.read_text(encoding="utf-8")) if out_p.exists() else {}
    record("V46F", "rules_check --json-out 落盘 routing_constraints，默认拒覆盖(2)，--overwrite 放行(0)",
           c1 == 0 and c2 == 2 and c3 == 0 and isinstance(saved.get("routing_constraints"), dict)
           and saved["routing_constraints"].get("min_track_width_mm") == 0.127,
           f"codes={(c1, c2, c3)} has_rc={'routing_constraints' in saved}")

    # V46G: audit_pcb_all 七维全绿 PASS 与单维(重叠)失败即整机 BLOCK
    clean_board = {
        "unit": "pcb_mil",
        "complete_topology": True,
        "holes": [{"id": "MH1", "kind": "mounting_hole", "net": "", "x": 100, "y": 100, "hole_dia_mil": 118.11, "locked": True}],
        "components": [
            {"ref": "U1", "layer": 1, "x": 400, "y": 400, "bbox": [350, 350, 450, 450]},
            {"ref": "R1", "layer": 1, "x": 700, "y": 400, "bbox": [650, 380, 750, 420]},
        ],
        "pad_centers": [
            {"net": "5V", "layer": 1, "x": 400, "y": 400, "width_mil": 40, "height_mil": 40},
            {"net": "5V", "layer": 1, "x": 700, "y": 400, "width_mil": 40, "height_mil": 40},
        ],
        "tracks": [
            {"id": "T1", "net": "5V", "layer": 1, "x1": 400, "y1": 400, "x2": 700, "y2": 400, "width_mil": 20},
        ],
        "polylines": [],
        "via_centers": [],
        "pours": [],
        "silk_attrs": [
            {"id": "sa1", "val": "U1", "layer": 3, "rotation": 0, "font_size_mil": 36, "line_width_mil": 6, "bbox": [350, 470, 410, 506]},
            {"id": "sa2", "val": "R1", "layer": 3, "rotation": 0, "font_size_mil": 36, "line_width_mil": 6, "bbox": [650, 440, 710, 476]},
        ],
        "silk_strings": [],
    }
    base_holes = prg.extract_protected_holes(clean_board, prg.load_routing_rules())
    pw_rules = {"nets": [{"net": "5V", "min_width_mm": 0.4}]}
    pl_rules = {"rules": [{"id": "P1", "type": "near", "ref_a": "U1", "ref_b": "R1", "max_mm": 12.0}]}
    rep_all_ok = prg.audit_pcb_all(clean_board, baseline=base_holes, placement_rules=pl_rules, power_rules=pw_rules)
    bad_board = copy.deepcopy(clean_board)
    bad_board["components"][1]["bbox"] = [420, 380, 520, 420]
    rep_all_bad = prg.audit_pcb_all(bad_board, baseline=base_holes, placement_rules=pl_rules, power_rules=pw_rules)
    record("V46G", "audit_pcb_all 七维综合守卫全绿 PASS，任一维(器件重叠)失守即整机 BLOCK",
           rep_all_ok["overall"] == "PASS" and rep_all_ok["block_count"] == 0
           and all(g["status"] == "PASS" for g in rep_all_ok["gates"].values())
           and rep_all_bad["overall"] == "BLOCK" and rep_all_bad["gates"]["check_overlaps"]["status"] == "BLOCK",
           f"ok={rep_all_ok['overall']}/{ {k: v['status'] for k, v in rep_all_ok['gates'].items()} } bad={rep_all_bad['overall']}")

    # V46H: CLI audit-all --input 离线七维全绿(0)落盘与重叠阻断(1)
    with tempfile.TemporaryDirectory() as td:
        b_ok = Path(td) / "board_ok.json"
        b_bad = Path(td) / "board_bad.json"
        h_base = Path(td) / "mech.json"
        out_rep = Path(td) / "audit.json"
        b_ok.write_text(json.dumps(clean_board), encoding="utf-8")
        b_bad.write_text(json.dumps(bad_board), encoding="utf-8")
        h_base.write_text(json.dumps(base_holes), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            ca_ok = prg.main(["audit-all", "--input", str(b_ok), "--baseline", str(h_base), "--json-out", str(out_rep)])
            ca_bad = prg.main(["audit-all", "--input", str(b_bad), "--baseline", str(h_base)])
        audit_saved = json.loads(out_rep.read_text(encoding="utf-8")) if out_rep.exists() else {}
    record("V46H", "CLI audit-all 离线七维全绿(0)并写 JSON 报告，器件重叠阻断(1)",
           ca_ok == 0 and ca_bad == 1 and audit_saved.get("overall") == "PASS"
           and len(audit_saved.get("gates") or {}) == 7,
           f"codes={(ca_ok, ca_bad)} overall={audit_saved.get('overall')}")

    # V46I: known-pitfalls.json 含 PC-08..PC-11（均含 evidence）且 BR-04 已对齐 PC-09
    kp = json.loads((ROOT / "data" / "known-pitfalls.json").read_text(encoding="utf-8"))
    by_id = {p["id"]: p for p in kp.get("pitfalls", [])}
    record("V46I", "known-pitfalls.json 收录 PC-08..11（含实测 evidence）且 BR-04 已对齐 PC-09 禁自动布线",
           all(k in by_id and by_id[k].get("evidence") for k in ("PC-08", "PC-09", "PC-10", "PC-11"))
           and "PC-09" in str(by_id.get("BR-04", {}).get("countermeasure", "")),
           f"pc_keys={sorted(k for k in by_id if k.startswith('PC-'))}")


def test_v047_sch_pcb_sync_guard():
    import sch_pcb_sync_guard as spg

    def mk_nl(comps):
        return json.dumps({"version": "2.0.0", "components": comps}, ensure_ascii=False)

    base_comps = {
        "u1": {
            "props": {
                "Designator": "R1", "Unique ID": "u1", "FootprintName": "R0603",
                "Device": "dev1", "Value": "10kΩ", "Manufacturer Part": "0603WAF1002T5E",
                "Supplier Part": "C25804", "Add into BOM": "yes",
            },
            "pinInfoMap": {"1": {"net": "3V3", "name": "1"}, "2": {"net": "$1N10", "name": "2"}},
        },
        "u2": {
            "props": {
                "Designator": "C1", "Unique ID": "u2", "FootprintName": "C0603",
                "Device": "dev2", "Value": "100nF", "Manufacturer Part": "CC0603KRX7R9BB104",
                "Supplier Part": "C14663", "Add into BOM": "yes",
            },
            "pinInfoMap": {"1": {"net": "$1N10", "name": "1"}, "2": {"net": "GND", "name": "2"}},
        },
    }
    other_board_nl = mk_nl({
        "x1": {
            "props": {"Designator": "U99", "Unique ID": "x1", "FootprintName": "QFN-16"},
            "pinInfoMap": {"1": {"net": "GND", "name": "1"}},
        }
    })
    base_rec = {
        "board": "DemoBoard", "pcbName": "PCB1",
        "schNetlist": mk_nl(base_comps),
        "pcbNetlist": [other_board_nl, mk_nl(base_comps)],  # 验证 SC-16 多板数组精准匹配
        "pcbComponents": [{"designator": "R1"}, {"designator": "C1"}],
        "schErc": [],
        "pcbNetUsage": {"pad": {"3V3": 1, "$1N10": 2, "GND": 1}, "line": {"$1N10": 2}, "via": {}, "pour": {"GND": 1}, "fill": {}},
        "pcbDrcCats": [],
    }

    # V47A: 完全同步 + SC-16 多板网表数组精准匹配 -> PASS / SYNC_OK
    r_ok = spg.evaluate_board_sync(base_rec)
    record("V47A", "sch_pcb_sync_guard 多板网表数组精准匹配且全绿 PASS(SYNC_OK)",
           r_ok["status"] == "PASS" and r_ok["recommended_action"] == "SYNC_OK" and not r_ok["blocks"],
           f"status={r_ok['status']} action={r_ok['recommended_action']} blocks={r_ok['blocks']}")

    # V47B: 原理图悬空 ERC（防反向毁板导入 SC-17）-> BLOCK / DO_NOT_IMPORT_TO_PCB
    import copy
    rec_float = copy.deepcopy(base_rec)
    sch_f = json.loads(rec_float["schNetlist"])
    sch_f["components"]["u1"]["pinInfoMap"]["2"]["net"] = ""
    rec_float["schNetlist"] = json.dumps(sch_f)
    rec_float["schErc"] = [{"type": "warn", "rule": "CHECKFLOATPIN", "primitives": [{"designator": "R1", "name": "2"}]}]
    r_float = spg.evaluate_board_sync(rec_float)
    record("V47B", "原理图存在悬空引脚 ERC 时强制阻断为 DO_NOT_IMPORT_TO_PCB(防毁板导入)",
           r_float["status"] == "BLOCK" and r_float["recommended_action"] == "DO_NOT_IMPORT_TO_PCB"
           and any(b["code"] == "SYNC.SCH_FLOATING_ERC" for b in r_float["blocks"]),
           f"action={r_float['recommended_action']} codes={[b['code'] for b in r_float['blocks']]}")

    # V47C: 仅改 Value/MPN/C 编号/BOM（原生 DRC 常不报 Netlist Error）-> BLOCK / IMPORT_CHANGES_REQUIRED
    rec_bom = copy.deepcopy(base_rec)
    sch_b = json.loads(rec_bom["schNetlist"])
    sch_b["components"]["u1"]["props"]["Value"] = "4.7kΩ"
    sch_b["components"]["u1"]["props"]["Supplier Part"] = "C23162"
    rec_bom["schNetlist"] = json.dumps(sch_b)
    r_bom = spg.evaluate_board_sync(rec_bom)
    codes_bom = {b["code"] for b in r_bom["blocks"]}
    record("V47C", "原理图改 Value/C 编号但未导入 PCB 被捕获为 IMPORT_CHANGES_REQUIRED",
           r_bom["status"] == "BLOCK" and r_bom["recommended_action"] == "IMPORT_CHANGES_REQUIRED"
           and {"SYNC.VALUE_MISMATCH", "SYNC.SUPPLIER_PART_MISMATCH"} <= codes_bom,
           f"action={r_bom['recommended_action']} codes={sorted(codes_bom)}")

    # V47D: 仅 $1N 自动网名重编号（拓扑同构）-> BLOCK / SYNC_AUTO_NET_NAMES
    rec_auto = copy.deepcopy(base_rec)
    sch_a = json.loads(rec_auto["schNetlist"])
    sch_a["components"]["u1"]["pinInfoMap"]["2"]["net"] = "$1N99"
    sch_a["components"]["u2"]["pinInfoMap"]["1"]["net"] = "$1N99"
    rec_auto["schNetlist"] = json.dumps(sch_a)
    r_auto = spg.evaluate_board_sync(rec_auto)
    record("V47D", "仅 $1N 自动网名重编号且拓扑一致识别为 SYNC_AUTO_NET_NAMES",
           r_auto["status"] == "BLOCK" and r_auto["recommended_action"] == "SYNC_AUTO_NET_NAMES"
           and any(b["code"] == "SYNC.AUTO_NET_RENUMBERED" for b in r_auto["blocks"]),
           f"action={r_auto['recommended_action']} codes={[b['code'] for b in r_auto['blocks']]}")

    # V47E: CLI --input 退出码与 --json-out 落盘验证
    with tempfile.TemporaryDirectory() as td:
        p_ok = Path(td) / "ok.json"
        p_bad = Path(td) / "bad.json"
        p_out = Path(td) / "rep.json"
        p_ok.write_text(json.dumps(base_rec), encoding="utf-8")
        p_bad.write_text(json.dumps(rec_float), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            c_ok = spg.main(["--input", str(p_ok), "--json-out", str(p_out)])
            c_bad = spg.main(["--input", str(p_bad)])
        saved = json.loads(p_out.read_text(encoding="utf-8")) if p_out.exists() else {}
    record("V47E", "sch_pcb_sync_guard CLI 离线退出码(0/1)与 JSON 报告落盘正常",
           c_ok == 0 and c_bad == 1 and (saved.get("reports") or [{}])[0].get("recommended_action") == "SYNC_OK",
           f"codes={(c_ok, c_bad)}")

    # V47F: known-pitfalls.json 含 SC-16 / SC-17，且 SKILL.md 与 universal-workflow.md 固化同步矩阵与红线
    kp = json.loads((ROOT / "data" / "known-pitfalls.json").read_text(encoding="utf-8"))
    by_id = {p["id"]: p for p in kp.get("pitfalls", [])}
    sk_txt = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    uw_txt = (ROOT / "references" / "universal-workflow.md").read_text(encoding="utf-8")
    record("V47F", "known-pitfalls 含 SC-16/SC-17 且 SKILL.md/universal-workflow.md 固化同步矩阵与防毁板红线",
           all(k in by_id and by_id[k].get("evidence") for k in ("SC-16", "SC-17"))
           and "sch_pcb_sync_guard.py" in sk_txt and "DO_NOT_IMPORT_TO_PCB" in sk_txt
           and "原理图变更 → 导入更新 PCB 强制触发矩阵" in uw_txt,
           f"sc_keys={sorted(k for k in by_id if k.startswith('SC-'))}")


def test_v048_incremental_rev_and_bom():
    import copy
    import pcb_routing_guard as prg
    import sch_pcb_sync_guard as spg

    # V48A: verify_frozen_board 完好通过（含同层同网共线合并兼容 + 变动网/变动件豁免）
    base_snap = {
        "components": [
            {"ref": "U1", "layer": 1, "x": 1000, "y": 1000},
            {"ref": "R_MUT", "layer": 1, "x": 2000, "y": 1000},
        ],
        "lines": [
            {"id": "L1", "net": "CORE_CLK", "layer": 1, "w": 6, "x1": 1000, "y1": 1000, "x2": 1200, "y2": 1000},
            {"id": "L2", "net": "CORE_CLK", "layer": 1, "w": 6, "x1": 1200, "y1": 1000, "x2": 1400, "y2": 1000},
            {"id": "L_MUT", "net": "NEW_SIG", "layer": 1, "w": 6, "x1": 2000, "y1": 1000, "x2": 2200, "y2": 1000},
        ],
        "vias": [
            {"id": "V1", "net": "CORE_CLK", "x": 1400, "y": 1000, "dia": 20},
            {"id": "V_MUT", "net": "NEW_SIG", "x": 2200, "y": 1000, "dia": 20},
        ],
    }
    cur_ok = {
        "components": [
            {"ref": "U1", "layer": 1, "x": 1000.5, "y": 1000.0},
            {"ref": "R_MUT", "layer": 1, "x": 2500, "y": 1500},
        ],
        "lines": [
            # L1+L2 被 EDA 共线合并为一条新 ID 线段，冻结守卫仍应判完好
            {"id": "L_MERGED", "net": "CORE_CLK", "layer": 1, "w": 6, "x1": 1000, "y1": 1000, "x2": 1400, "y2": 1000},
        ],
        "vias": [
            {"id": "V1_NEWID", "net": "CORE_CLK", "x": 1400.2, "y": 1000.0, "dia": 20},
        ],
    }
    r_ok = prg.verify_frozen_board(base_snap, cur_ok, mutable_nets=["NEW_SIG"], mutable_comps=["R_MUT"])
    record("V48A", "verify_frozen_board 冻结区全绿 PASS(兼容共线合并与变动豁免)",
           r_ok["overall"] == "PASS" and r_ok["issue_count"] == 0
           and r_ok["frozen_comps"] == {"ok": 1, "total": 1}
           and r_ok["frozen_lines"] == {"ok": 2, "total": 2}
           and r_ok["frozen_vias"] == {"ok": 1, "total": 1},
           f"res={r_ok}")

    # V48B: verify_frozen_board 硬拦冻结器件移位、冻结走线缺失、冻结过孔误删
    cur_bad = copy.deepcopy(cur_ok)
    cur_bad["components"][0]["x"] = 1050
    cur_bad["lines"] = []
    cur_bad["vias"] = []
    r_bad = prg.verify_frozen_board(base_snap, cur_bad, mutable_nets=["NEW_SIG"], mutable_comps=["R_MUT"])
    bad_codes = {i["code"] for i in r_bad["issues"]}
    record("V48B", "verify_frozen_board 硬拦冻结器件移位/走线缺失/过孔误删(BLOCK)",
           r_bad["overall"] == "BLOCK"
           and {"PCB.FROZEN.COMP_MOVED", "PCB.FROZEN.LINE_MODIFIED", "PCB.FROZEN.VIA_DELETED"} <= bad_codes,
           f"codes={sorted(bad_codes)}")

    # V48C: CLI verify-frozen 离线退出码(0/1)与 JSON 报告输出
    with tempfile.TemporaryDirectory() as td:
        p_b = Path(td) / "base.json"
        p_ok = Path(td) / "cur_ok.json"
        p_bad = Path(td) / "cur_bad.json"
        p_out = Path(td) / "vf.json"
        p_b.write_text(json.dumps(base_snap), encoding="utf-8-sig")
        p_ok.write_text(json.dumps(cur_ok), encoding="utf-8")
        p_bad.write_text(json.dumps(cur_bad), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            c_ok = prg.main(["verify-frozen", "--baseline", str(p_b), "--current", str(p_ok),
                             "--mutable-nets", "NEW_SIG", "--mutable-comps", "R_MUT", "--json-out", str(p_out)])
            c_bad = prg.main(["verify-frozen", "--baseline", str(p_b), "--current", str(p_bad),
                              "--mutable-nets", "NEW_SIG", "--mutable-comps", "R_MUT"])
        saved = json.loads(p_out.read_text(encoding="utf-8")) if p_out.exists() else {}
    record("V48C", "CLI verify-frozen 离线退出码(0/1)与 JSON 落盘正常",
           c_ok == 0 and c_bad == 1 and saved.get("overall") == "PASS",
           f"codes={(c_ok, c_bad)} overall={saved.get('overall')}")

    # V48D: sch_pcb_sync_guard --baseline-erc 过滤旧板历史 NC 悬空脚，新增悬空仍强拦 + spec_check UTF-8 BOM 兼容
    mk_nl = lambda comps: json.dumps({"version": "2.0.0", "components": comps}, ensure_ascii=False)
    comps = {"u1": {"props": {"Designator": "U1", "Unique ID": "u1", "FootprintName": "QFP"},
                    "pinInfoMap": {"1": {"net": "GND", "name": "GND"}}}}
    hist_erc = [{"type": "warn", "rule": "CHECKFLOATPIN", "primitives": [{"designator": "U1", "name": "NC1"}]}]
    rec_hist = {
        "board": "RevBoard", "pcbName": "PCB_REV",
        "schNetlist": mk_nl(comps), "pcbNetlist": [mk_nl(comps)],
        "pcbComponents": [{"designator": "U1"}],
        "schErc": hist_erc,
        "pcbNetUsage": {"pad": {"GND": 1}, "line": {}, "via": {}, "pour": {}, "fill": {}},
        "pcbDrcCats": [],
    }
    r_hist_pass = spg.evaluate_board_sync(rec_hist, baseline_erc=hist_erc)
    rec_new_float = copy.deepcopy(rec_hist)
    rec_new_float["schErc"] = hist_erc + [{"type": "warn", "rule": "CHECKFLOATPIN", "primitives": [{"designator": "U1", "name": "NEW_FLOAT"}]}]
    r_new_block = spg.evaluate_board_sync(rec_new_float, baseline_erc=hist_erc)
    with tempfile.TemporaryDirectory() as td:
        bom_p = Path(td) / "bom.json"
        bom_p.write_text(json.dumps({"layers": 2, "copper_oz": 1}), encoding="utf-8-sig")
        loaded_bom = sc.load_json(bom_p)
    record("V48D", "sch_pcb_sync_guard --baseline-erc 放行旧板历史 NC(降级 WARN)仍阻断新增悬空，且 load_json 兼容 UTF-8 BOM",
           r_hist_pass["status"] == "PASS"
           and any(w["code"] == "SYNC.SCH_FLOATING_ERC_HISTORICAL" for w in r_hist_pass["warns"])
           and r_new_block["status"] == "BLOCK" and r_new_block["recommended_action"] == "DO_NOT_IMPORT_TO_PCB"
           and loaded_bom.get("layers") == 2,
           f"hist={r_hist_pass['status']} new={r_new_block['recommended_action']}")

    # V48E: known-pitfalls 收录 SC-18 / PC-12 / PC-13 且 SKILL.md 升至 0.43 并包含 verify-frozen
    kp = json.loads((ROOT / "data" / "known-pitfalls.json").read_text(encoding="utf-8"))
    by_id = {p["id"]: p for p in kp.get("pitfalls", [])}
    sk_txt = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    record("V48E", "known-pitfalls 收录 SC-18/PC-12/PC-13（含 evidence）且 SKILL.md 同步 verify-frozen",
           all(k in by_id and by_id[k].get("evidence") for k in ("SC-18", "PC-12", "PC-13"))
           and "verify-frozen" in sk_txt,
           f"has={[k for k in ('SC-18', 'PC-12', 'PC-13') if k in by_id]}")


def test_v049_rev_highspeed_guard():
    import pcb_routing_guard as prg

    base_snap = {
        "components": [{"ref": "U1", "x": 1000, "y": 1000, "layer": 1}],
        "lines": [
            {"id": "L_HS", "net": "USB_DP1", "layer": 1, "w": 6, "x1": 1000, "y1": 1000, "x2": 1300, "y2": 1000},
            {"id": "L_LS", "net": "GPIO90", "layer": 1, "w": 6, "x1": 1000, "y1": 1100, "x2": 1300, "y2": 1100},
        ],
        "vias": [
            {"id": "V_LS", "net": "GPIO90", "x": 1300, "y": 1100, "dia": 20},
        ],
    }
    # V49A: allow_low_speed_adjust=True 时，仅微调低速老线(GPIO90) → PASS_WITH_WARN (退出码 0)，高速老线完好
    cur_ls_adj = {
        "components": [{"ref": "U1", "x": 1000, "y": 1000, "layer": 1}],
        "lines": [
            {"id": "L_HS", "net": "USB_DP1", "layer": 1, "w": 6, "x1": 1000, "y1": 1000, "x2": 1300, "y2": 1000},
            {"id": "L_LS_NEW", "net": "GPIO90", "layer": 1, "w": 6, "x1": 1000, "y1": 1150, "x2": 1300, "y2": 1150},
        ],
        "vias": [],
    }
    r_ls = prg.verify_frozen_board(base_snap, cur_ls_adj, allow_low_speed_adjust=True)
    record("V49A", "verify_frozen_board --allow-low-speed-adjust 低速微调降级 WARN 放行(高速线未动)",
           r_ls["overall"] == "PASS_WITH_WARN" and r_ls["issue_count"] == 0
           and r_ls["warning_count"] == 2
           and all(w["code"] == "PCB.FROZEN.LOW_SPEED_ADJUSTED" for w in r_ls["warnings"]),
           f"res={r_ls}")

    # V49B: 即便开启 allow_low_speed_adjust=True，篡改高速老线(USB_DP1)仍强制 BLOCK(PCB.FROZEN.HIGH_SPEED_MODIFIED)
    cur_hs_bad = {
        "components": [{"ref": "U1", "x": 1000, "y": 1000, "layer": 1}],
        "lines": [
            {"id": "L_LS", "net": "GPIO90", "layer": 1, "w": 6, "x1": 1000, "y1": 1100, "x2": 1300, "y2": 1100},
        ],
        "vias": [{"id": "V_LS", "net": "GPIO90", "x": 1300, "y": 1100, "dia": 20}],
    }
    with tempfile.TemporaryDirectory() as td:
        pb = Path(td) / "b.json"; pls = Path(td) / "ls.json"; phs = Path(td) / "hs.json"
        pb.write_text(json.dumps(base_snap), encoding="utf-8")
        pls.write_text(json.dumps(cur_ls_adj), encoding="utf-8")
        phs.write_text(json.dumps(cur_hs_bad), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            c_ls = prg.main(["verify-frozen", "--baseline", str(pb), "--current", str(pls), "--allow-low-speed-adjust"])
            c_hs = prg.main(["verify-frozen", "--baseline", str(pb), "--current", str(phs), "--allow-low-speed-adjust"])
    r_hs = prg.verify_frozen_board(base_snap, cur_hs_bad, allow_low_speed_adjust=True)
    record("V49B", "verify-frozen --allow-low-speed-adjust 严防高速老线被篡改(BLOCK=1)且低速微调返回 0",
           r_hs["overall"] == "BLOCK" and c_ls == 0 and c_hs == 1
           and any(i["code"] == "PCB.FROZEN.HIGH_SPEED_MODIFIED" for i in r_hs["issues"]),
           f"codes={(c_ls, c_hs)} issues={r_hs['issues']}")

    # V49C: known-pitfalls 收录 SC-19/PC-14/PC-15/PC-16，design-rules 含 high_speed_net_patterns 且 SKILL.md 为 0.47
    kp = json.loads((ROOT / "data" / "known-pitfalls.json").read_text(encoding="utf-8"))
    by_id = {p["id"]: p for p in kp.get("pitfalls", [])}
    dr = json.loads((ROOT / "data" / "design-rules.json").read_text(encoding="utf-8"))
    sk_txt = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    need = ("SC-19", "PC-14", "PC-15", "PC-16")
    audit_ref = 'references/power-rf-audit.md'
    guide = (ROOT / audit_ref).read_text(encoding='utf-8')
    record("V52A", "射频和电源复核入口覆盖版本、天线、保护、回流与并联端子",
           audit_ref in sk_txt and all(key in guide for key in ['旧版已验证', '天线', '保护', '回流', '并联端子']),
           audit_ref)
    record("V49C", "v0.56 知识库(SC-19/PC-14..16)、高速特征规则库与 SKILL.md 0.56 一致",
           all(k in by_id and by_id[k].get("evidence") for k in need)
           and len(dr["pcb"]["routing"].get("high_speed_net_patterns") or []) >= 15
           and 'version: "0.56"' in sk_txt,
           f"has={[k for k in need if k in by_id]}")
    cli_ref = (ROOT / "references" / "cli-runtime.md").read_text(encoding="utf-8")
    snap_js = prg.LIVE_BOARD_SNAPSHOT_JS
    record("V53A", "v0.48 收录 SC-20/PC-17、局域屏蔽环规范与 snapshot-board 铺铜/禁铺采集加固",
           all(k in by_id and by_id[k].get("evidence") for k in ("SC-20", "PC-17"))
           and "局域" in guide and "PROHIBIT COPPER" in guide
           and "SC-20" in cli_ref and "PC-17" in cli_ref
           and "prohibit_regions" in snap_js and "cp.getSource()" in snap_js,
           "missing v0.48 artifacts")
    demo_board = {
        "prohibit_regions": [
            {"id": "reg_all", "layer": 12, "poly": [["R", 100, 200, 100, 100, 0, 0]]},
            {"id": "reg_l1",  "layer": 1,  "poly": [500, 500, "L", 600, 500, 600, 600, 500, 600, 500, 500]},
        ],
        "pads": [
            {"id": "p_gnd_hit",  "net": "GND",       "layer": 12, "x": 150, "y": 150},
            {"id": "p_earth_ok", "net": "GND_EARTH", "layer": 12, "x": 150, "y": 150},
            {"id": "p_l2_ok",    "net": "GND",       "layer": 2,  "x": 550, "y": 550},
            {"id": "p_l1_hit",   "net": "GND",       "layer": 1,  "x": 550, "y": 550},
            {"id": "p_out_ok",   "net": "GND",       "layer": 12, "x": 900, "y": 900},
        ],
    }
    hits53 = prg.find_gnd_pads_in_prohibit_regions(demo_board)
    hit_pairs = {(h["pad_id"], h["region_id"]) for h in hits53}
    record("V53B", "find_gnd_pads_in_prohibit_regions 精准检出被历史禁铺反锁的 GND 焊盘(PC-17)",
           hit_pairs == {("p_gnd_hit", "reg_all"), ("p_l1_hit", "reg_l1")},
           f"hits={hits53}")
    record("V54A", "v0.49 收录 PC-18、第一性原理禁铺独立裁决与两轮跳板缝合地孔规范",
           "PC-18" in by_id and bool(by_id["PC-18"].get("evidence"))
           and "第一性原理" in guide and "两轮跳板" in guide
           and "PC-18" in cli_ref and "第一性原理" in sk_txt,
           "missing v0.49 PC-18 artifacts")
    route_prio = (ROOT / "references" / "routing-priorities.md").read_text(encoding="utf-8")
    record("V55A", "v0.50 收录 PC-19、跨封装接口统筹间距与主干衔接零锐角验收闭环",
           "PC-19" in by_id and bool(by_id["PC-19"].get("evidence"))
           and "PC-19" in cli_ref and "PC-19" in route_prio
           and "45° 锐角" in route_prio,
           "missing v0.50 PC-19 artifacts")
    api_ref = (ROOT / "references" / "api-map.md").read_text(encoding="utf-8")
    lib_ref = (ROOT / "references" / "library-selection.md").read_text(encoding="utf-8")
    record("V56A", "v0.51 收录 SC-21..23/PC-20、免切页离线审计、Unique ID 还原、setNoConnect 与三段 BOM 归一化规范",
           all(k in by_id and by_id[k].get("evidence") for k in ("SC-21", "SC-22", "SC-23", "PC-20"))
           and "SC-21" in cli_ref and "PC-20" in cli_ref
           and "getSchematicFile" in api_ref and "setNoConnect" in api_ref
           and "uniqueId" in api_ref and "三段" in lib_ref,
           "missing v0.51 SC-21..23/PC-20 artifacts")

    # V57A-V57D: v0.52 制造与布线守卫实战加固
    import gerber_parse as gp57
    oval_gbr = (
        "%FSLAX45Y45*%\n%MOMM*%\n"
        "%AMOval*1,1,$1,$2,$3*1,1,$1,$4,$5*20,1,$1,$2,$3,$4,$5,0*%\n"
        "%ADD13Oval,0.635X-0.17961X0.17961X0.17961X-0.17961*%\n"
        "G54D13*\nX1000000Y2000000D03*\nM02*\n"
    )
    g_oval = gp57.parse_gerber(oval_gbr)
    ap13 = g_oval["apertures"].get(13) or {}
    exp_dim = 2 * 0.17961 + 0.635
    record("V57A", "gerber_parse 精确解析 EasyEDA v4.1+ 旋转 Oval aperture 宏且无 UNKNOWN 告警",
           g_oval["unknown_flash"] == 0 and not g_oval["unknown_shapes"]
           and ap13.get("w") is not None and abs(ap13["w"] - exp_dim) < 1e-4
           and ap13.get("h") is not None and abs(ap13["h"] - exp_dim) < 1e-4,
           f"ap13={ap13} unk={g_oval['unknown_shapes']}")

    import bom_cpl_guard as bc57
    with tempfile.TemporaryDirectory() as td57:
        tdp = Path(td57)
        bom_p = tdp / "b.csv"
        cpl_p = tdp / "c.csv"
        out_d = tdp / "out"
        out_d.mkdir()
        bom_p.write_text(
            "Comment,Designator,Footprint,Quantity,Supplier Part\n"
            "2.2R,R11,R0603,1,C22939\n",
            encoding="utf-8",
        )
        cpl_p.write_text(
            "Designator,Mid X,Mid Y,Layer,Rotation,Value\n"
            "R11,10.0mm,20.0mm,T,0,2.2R\n"
            "R259,15.0mm,25.0mm,T,180,NC(DNP)\n",
            encoding="utf-8",
        )
        items_pre, _ = bc57.run_checks(str(bom_p), str(cpl_p), (50.0, 50.0))
        set_blk = [i for i in items_pre if i["id"] == "X.BOM_CPL.SET"]
        has_dnp_hint = bool(set_blk) and set_blk[0]["status"] == "BLOCK" and "--filter-cpl-by-bom" in set_blk[0]["msg"]
        buf57 = io.StringIO()
        with contextlib.redirect_stdout(buf57):
            rc_norm = bc57.main(["normalize", "--bom", str(bom_p), "--cpl", str(cpl_p), "--out-dir", str(out_d), "--filter-cpl-by-bom"])
        norm_bom = out_d / "b.normalized.csv"
        norm_cpl = out_d / "c.normalized.csv"
        jout = out_d / "check.json"
        with contextlib.redirect_stdout(io.StringIO()):
            rc_chk = bc57.main(["check", "--bom", str(norm_bom), "--cpl", str(norm_cpl), "--board-size", "50x50", "--json-out", str(jout)])
        jdata = json.loads(jout.read_text(encoding="utf-8")) if jout.exists() else {}
        set_pass = any(i["id"] == "X.BOM_CPL.SET" and i["status"] == "PASS" for i in jdata.get("items", []))
        record("V57B", "bom_cpl_guard 识别 DNP 差集并经 --filter-cpl-by-bom 清洗后通过 check --json-out",
               has_dnp_hint and rc_norm == 0 and "R259" in buf57.getvalue() and rc_chk == 0 and set_pass,
               f"hint={has_dnp_hint} rc_norm={rc_norm} rc_chk={rc_chk} set_pass={set_pass}")

    import pcb_routing_guard as pg57
    cfg57 = pg57.load_routing_rules()
    raw_pad_in = {
        "unit": "pcb_mil",
        "complete_topology": True,
        "pad_centers": [
            {"x": 895.7, "y": 1075.2, "layer": 1, "net": "SIG1", "w": 31.8, "h": 34.0, "rotation": 0},
            {"x": 960.0, "y": 1075.2, "layer": 1, "net": "SIG1", "w": 31.8, "h": 34.0, "rotation": 0},
        ],
        "via_centers": [],
        "pours": [],
        "tracks": [
            # 端点 (883.04, 1075.2) 位于 R0603 焊盘铜皮内 (距中心 12.66 < 半宽 15.90)，不应报假残桩
            {"id": "t_in", "net": "SIG1", "layer": 1, "x1": 960.0, "y1": 1075.2, "x2": 883.04, "y2": 1075.2},
            # 端点 (850.0, 1075.2) 明显伸出焊盘外，必须拦截真残桩
            {"id": "t_out", "net": "SIG2", "layer": 1, "x1": 960.0, "y1": 1200.0, "x2": 850.0, "y2": 1200.0},
        ],
    }
    rep57 = pg57.check_routing_angles(raw_pad_in, cfg57)
    stubs57 = [v for v in rep57["violations"] if v["code"] == "PCB.ROUTE.DANGLING_STUB"]
    stub_nets = {v["net"] for v in stubs57}
    record("V57C", "check-routing 豁免落入同网焊盘铜皮内的端点同时严格拦截盘外真残桩",
           "SIG1" not in stub_nets and "SIG2" in stub_nets,
           f"stubs={stubs57}")

    gbr_ref = (ROOT / "references" / "gerber-export.md").read_text(encoding="utf-8")
    bc_ref = (ROOT / "references" / "bom-cpl.md").read_text(encoding="utf-8")
    record("V57D", "v0.52 收录 SC-24/PC-21/BR-07、Oval 宏与 --filter-cpl-by-bom 文档一致",
           all(k in by_id and by_id[k].get("evidence") for k in ("SC-24", "PC-21", "BR-07"))
           and all(k in cli_ref for k in ("SC-24", "PC-21", "BR-07"))
           and "Oval" in gbr_ref and "--filter-cpl-by-bom" in bc_ref,
           "missing v0.52 artifacts")

    # V58A-V58D: v0.53 大板提速、擦边焊盘检出、重叠分层与复检交叉核验纪律
    fix_zip = ROOT / "tests" / "fixtures" / "synthetic_2layer_fs45.zip"
    bw58, bh58, bmin58, bmax58 = bc57.board_from_gerber(str(fix_zip))
    record("V58A", "bom_cpl_guard.board_from_gerber 仅解析板框层且精确返回尺寸与坐标范围",
           abs(bw58 - 60.0) < 1e-3 and abs(bh58 - 40.0) < 1e-3 and bmin58 is not None and bmax58 is not None,
           f"got={(bw58, bh58, bmin58, bmax58)}")

    import gerber_guard as gg58
    f58 = gg58.read_package(str(fix_zip))
    _it58, m58, _n58, _l58 = gg58.check_package(f58, {"layers": 2, "copper_oz": 1, "edge": "routed"})
    record("V58B", "gerber_guard 空间索引与 Sweep-line 加速后四项核心几何反推值完全准确",
           abs(m58.get("min_mask_bridge", -1) - 0.9) < 1e-3
           and abs(m58.get("min_silk_to_pad", -1) - 6.9957) < 1e-2
           and abs(m58.get("min_via_hole_edge_gap", -1) - 3.335) < 1e-2
           and abs(m58.get("min_via_outer_minus_drill", -1) - 0.3049) < 1e-2,
           f"meas={m58}")

    raw_graze = {
        "unit": "pcb_mil",
        "complete_topology": True,
        "pad_centers": [
            # 焊盘 1: (100, 100), 20x20 mil (半宽10), 仅有 1 条 w=8 mil 线在 y=112 (中心线在盘外 2 mil, 半宽 4 mil 擦边搭上)
            {"x": 100.0, "y": 100.0, "layer": 1, "net": "GRAZE_NET", "w": 20.0, "h": 20.0, "rotation": 0},
            # 焊盘 2: (200, 100), 20x20 mil, 既有中心线直入又有旁边擦过线，不应误报
            {"x": 200.0, "y": 100.0, "layer": 1, "net": "SOLID_NET", "w": 20.0, "h": 20.0, "rotation": 0},
        ],
        "via_centers": [],
        "pours": [],
        "tracks": [
            {"id": "tg1", "net": "GRAZE_NET", "layer": 1, "w": 8.0, "x1": 60.0, "y1": 112.0, "x2": 140.0, "y2": 112.0},
            {"id": "ts1", "net": "SOLID_NET", "layer": 1, "w": 8.0, "x1": 160.0, "y1": 100.0, "x2": 200.0, "y2": 100.0},
            {"id": "ts2", "net": "SOLID_NET", "layer": 1, "w": 8.0, "x1": 160.0, "y1": 112.0, "x2": 240.0, "y2": 112.0},
        ],
    }
    rep_g58 = pg57.check_routing_angles(raw_graze, cfg57)
    grazes = [w for w in (rep_g58["violations"] + rep_g58["warnings"]) if w["code"] == "PCB.ROUTE.PAD_GRAZING"]
    g_nets = {w["net"] for w in grazes}
    record("V58C", "check-routing 精准检出擦边焊盘 PCB.ROUTE.PAD_GRAZING 且不误报已中心接入焊盘",
           rep_g58.get("pad_grazing_count") == 1 and g_nets == {"GRAZE_NET"} and abs(grazes[0]["centerline_outside_mil"] - 2.0) < 0.05,
           f"grazes={grazes}")

    ov58 = pg57.check_component_overlaps({
        "unit": "mm",
        "board_bbox": [0, 0, 50, 50],
        "components": [
            {"ref": "R1", "layer": 1, "bbox": [10, 10, 14, 12], "pad_bbox": [10.5, 10.5, 13.5, 11.5]},
            {"ref": "R2", "layer": 1, "bbox": [13, 10, 17, 12], "pad_bbox": [14.0, 10.5, 16.5, 11.5]},  # 仅丝印外框重叠
            {"ref": "R3", "layer": 1, "bbox": [20, 20, 24, 22], "pad_bbox": [20.5, 20.5, 23.5, 21.5]},
            {"ref": "R4", "layer": 1, "bbox": [21, 20, 25, 22], "pad_bbox": [21.5, 20.5, 24.5, 21.5]},  # 致命焊盘叠压
        ],
    })
    led_ref = (ROOT / "references" / "verification-ledger.md").read_text(encoding="utf-8")
    record("V58D", "check-overlaps 拆出 body_envelope_overlap_count 并置顶焊盘叠压 + 台账含交叉核验条款",
           ov58["pad_overlap_count"] == 1 and ov58["body_envelope_overlap_count"] == 1
           and ov58["violations"][0].get("pad_overlap") is True
           and "候选线索" in led_ref and "board.json" in led_ref,
           f"ov58={ov58}")


# ───────────────────────── 在线(可选) ─────────────────────────
def test_live():
    import drc_check as dc
    import export_gerber as eg
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = dc.main(["--limit", "1"])
    record("L01", "在线：原生 DRC 可执行(返回 0/1)", code in (0, 1), f"exit={code}")
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "live.zip"
        with contextlib.redirect_stdout(io.StringIO()):
            code = eg.main(["--out", str(out), "--name", "T"])
        ok = code == 0 and out.exists() and zipfile.is_zipfile(out)
        record("L02", "在线：导出 Gerber 完整取回且为有效 zip", ok, f"exit={code}")
        if ok:
            c, o = run_guard(load(out))
            record("L03", "在线：新导出包通过 gerber_guard(无阻断)", c in (0, 1) and "GB.FILE.REQUIRED" not in o, f"exit={c}")


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    test_gerber(); test_bomcpl(); test_spec(); test_rules_check(); test_workflow_release_drift(); test_privacy_and_fixtures(); test_real_fixtures(); test_skill_spec(); test_guard_and_lint()
    test_gate_revocation(); test_release_hardening(); test_gerber_hardening(); test_gerber_geometry(); test_annular_ring(); test_silk_to_pad(); test_arc_and_round_pad(); test_uncovered_completeness(); test_unknown_aperture_warn(); test_fmt_and_outline_empty(); test_bomcpl_hardening()
    test_cli_hardening(); test_drc_hardening(); test_export_hardening(); test_pcb_routing_guard(); test_hw_calc(); test_chip_guard(); test_v029_audit_hardening(); test_v030_independent_audit_hardening(); test_schematic_aesthetics_guard(); test_v034_hw_review_hardening(); test_v035_orthogonal_45_chamfer(); test_v036_routing_stability_efficiency(); test_v037_absorbed_patterns(); test_v038_teardrop_guard(); test_v039_incremental_recheck(); test_v040_pad_center_exit_and_diff_pairs(); test_v041_topo_epad_and_rules_extra(); test_v042_review_hardening(); test_v043_schematic_zoning(); test_v044_pcb_silkscreen(); test_v045_schematic_ergonomics(); test_v046_senior_hw_sop_and_hard_guards(); test_v047_sch_pcb_sync_guard(); test_v048_incremental_rev_and_bom(); test_v049_rev_highspeed_guard()
    import sch_pcb_sync_guard as sg
    nl={"components":{"x":{"props":{"Designator":"U1","Unique ID":"x"},"pinInfoMap":{}}}}
    rec={"schNetlist":nl,"pcbNetlist":nl,"schErc":[{"type":"error","rule":"PIN2PAD","primitives":[]}]}
    check=sg.evaluate_board_sync(rec)
    record("V50A","空图元列表的 ERC error 也阻止整板导入",check["recommended_action"]=="DO_NOT_IMPORT_TO_PCB" and any(i["code"]=="SYNC.SCH_ERC_ERROR" for i in check["blocks"]),str(check))
    record("V50B","同位号候选无法区分时不按数组顺序猜",sg._match_pcb_netlist([nl,nl],[{"designator":"U1"}]) is None,"ambiguous")
    changed = json.loads(json.dumps(nl))
    changed["components"]["x"]["pinInfoMap"]["3"] = {"name":"NC","net":""}
    changed["components"]["x"]["props"]["Add into BOM"] = "no"
    delta = sg.compare_schematic_revisions(json.dumps(nl), changed)
    record("V50C","引脚缺失、NC 与 BOM 属性各自比较",len(delta["pin_changes"])==1 and len(delta["property_changes"])==1 and delta["pins_checked"]==1, str(delta))
    dup = {"components":{"a":nl["components"]["x"],"b":nl["components"]["x"]}}
    try:
        sg.compare_schematic_revisions(dup,nl)
        rejected = False
    except ValueError:
        rejected = True
    record("V50D","重复位号无法逐引脚比较时明确报错",rejected,"duplicate")

    import pcb_routing_guard as pg46
    names = ["LCDLED+", "LCDLED-", "USB_DP2", "USB_DM2", "RS485-A7", "RS485-B7",
             "ETH_TXP_", "ETH_TXN_", "DP_P2_", "DM_P2_", "CLK", "DAT0", "CANH2", "CANL2"]
    pairs = {(p["net_p"],p["net_n"]) for p in pg46._auto_detect_diff_pairs(names)}
    record("V51A","编号、后缀及 LED 电源排除",pairs=={("USB_DP2","USB_DM2"),("RS485-A7","RS485-B7"),("ETH_TXP_","ETH_TXN_"),("DP_P2_","DM_P2_"),("CANH2","CANL2")},str(pairs))
    paths = {"C":{"segments":[{"mm":20,"ps_per_mm":6}],"other_ps":10},
             "D":{"segments":[{"mm":10,"ps_per_mm":6},{"mm":10,"ps_per_mm":7}],"other_ps":5}}
    timing = pg46.timing_window
    r = timing(paths,"C",{"D":[-8,12]})["comparisons"]["D"]
    record("V51B","多段与封装时延按有符号窗口验证",r=={"skew_ps":5,"status":"IN_WINDOW"},str(r))
    r = timing(paths,"D",{"C":[1,10]})["comparisons"]["C"]
    record("V51C","负偏斜不取绝对值",r=={"skew_ps":-5,"status":"OUT_OF_WINDOW"},str(r))
    del paths["D"]["other_ps"]
    r = timing(paths,"C",{"D":[-8,12]})["comparisons"]["D"]
    record("V51D","缺少延时证据保留未知",r["status"]=="UNKNOWN",str(r))
    try:
        timing(paths,"C",{"D":[9,-1]})
        invalid=False
    except ValueError:
        invalid=True
    record("V51E","时延窗口顺序校验",invalid,"window")
    lane = ["IO20/MIPI_TX_D0P","IO21/MIPI_TX_D0N"]
    hits = pg46._auto_detect_diff_pairs(lane)
    record("V51F","复用功能前缀不同也能识别一对",len(hits)==1 and hits[0]["net_n"]==lane[1],str(hits))
    hits = pg46._auto_detect_diff_pairs(lane+["IO22/MIPI_TX_D0N"])
    record("V51G","多个同名复用候选保留歧义",not hits,str(hits))
    links={"components":{key:{"props":{"Designator":key},"pinInfoMap":{str(i+1):{"net":n}for i,n in enumerate(ns)}}for key,ns in {"A":["SIG"],"R":["SIG","LOAD"],"B":["LOAD"]}.items()}}
    got=sg.series_channel(links,("A",1),[("R",1,2)],("B",1))
    record("V51H","跨串阻依指定端点追踪",got==["SIG","LOAD"],str(got))
    try:
        sg.series_channel(links,("A",1),[("R",2,1)],("B",1))
        bad=False
    except ValueError:
        bad=True
    record("V51I","串联路径不连续时报错",bad,"break")
    import schematic_aesthetics_guard as sg54
    info = dict(source="live", page_uuid="intro", info_page=True, info_only_verified=True,
                sheet_bbox=[0,0,90,90], texts=[dict(content="Index",bbox=[2,2,30,10])])
    a54 = sg54.audit_aesthetics(info)
    record("V59A", "显式说明页仅作版面检查", a54["overall"] == "PASS_WITH_WARN", str(a54))
    def rejected(fn, *args):
        try:
            fn(*args)
        except ValueError:
            return True
        return False
    record("V59B", "拒绝空白、无图框、采集不完整和未声明的在线空页",
           all(rejected(sg54.audit_aesthetics, dict(info, **d)) for d in (
               dict(texts=[]),dict(texts=[dict(content=" " ,bbox=[0,0,1,1])]),
               dict(texts=[dict(content="Index")]),dict(sheet_bbox=None),
               dict(info_only_verified=False),dict(info_page=False))), "info")
    b54 = dict(page_uuid="b", issues=[])
    base54 = dict(pages=[a54,b54])
    d54 = sg54.diff_page_sets(base54,[dict(b54,issues=[dict(severity="BLOCK",code="x")]),dict(a54)])
    record("V59C", "多页按唯一标识对齐并识别新增阻断", d54["new_blocks"] == 1
           and rejected(sg54.diff_page_sets,base54,[a54])
           and rejected(sg54.diff_page_sets,base54,[a54,a54]),str(d54))
    header54 = '{"type":"DOCHEAD"}||{"docType":"SCH_PAGE","uuid":"a"}|\n'
    body54 = '{"type":"TEXT","id":"t"}||{"value":"A||B"}|\n'
    record("V59D", "跨类型重号、空页与多页误入单页预检",
           not sg54.check_source_ids(header54+body54)["duplicate_ids"]
           and bool(sg54.check_source_ids(header54+body54+body54.replace("TEXT","RECT"))["duplicate_ids"])
           and rejected(sg54.check_source_ids,header54)
           and rejected(sg54.check_source_ids,(header54+body54)*2), "ID")
    record("V59E", "当前画布源码允许末行无分隔符，截断 JSON 仍报错",
           sg54.check_source_ids(header54+body54.rstrip("|\n"))["unique_ids"] == 1
           and rejected(sg54.check_source_ids,header54+body54[:-4]),"source")
    mixed54 = dict(info, components=[dict(id="R1",ref="R1",bbox=[100,100,120,120])])
    record("V59F","带器件的说明页仍检查越界",
           sg54.audit_aesthetics(mixed54)["counts"]["blocks"] > 0,"mixed")
    import pcb_track_compare as tg55
    ln55 = dict(netName="USB", layerId=1, startX=0, startY=1, endX=10, endY=11, width=5)
    pieces55 = [dict(ln55, endX=4, endY=5),dict(ln55, startX=10, startY=11, endX=4, endY=5)]
    record("V60A","同网共线分段和反向",not tg55.geometry_delta([ln55],pieces55),"split")
    extra55 = tg55.geometry_delta([ln55],pieces55+[pieces55[0]])
    record("V60B","重复覆线保留重数",len(extra55)==1 and extra55[0]["change"]=="extra"
           and extra55[0]["xy"]==[0,1,4,5],"duplicate")
    record("V60C","层、宽、网络、残桩分别检出",all(tg55.geometry_delta([ln55],[dict(ln55,**kw)])
           for kw in [dict(layerId=2),dict(width=4),dict(netName="X"),dict(endY=12,endX=11)]),"fields")
    def doc55(uid="u",hole=12):
        import json
        return chr(10).join(json.dumps(dict(type=t,id=t))+"||"+json.dumps(v)+"|" for t,v in [
            ("DOCHEAD",dict(docType="PCB",uuid=uid)),("LINE",ln55),("VIA",dict(netName="USB",
            centerX=0,centerY=1,holeDiameter=hole,viaDiameter=20,viaType="NORMAL"))])
    record("V60D","过孔孔径差异",tg55.compare(doc55(),doc55())["match"]
           and not tg55.compare(doc55(),doc55(hole=10))["match"],"via")
    record("V60E","异板和无效输入拦截",rejected(tg55.compare,doc55(),doc55("z"))
           and rejected(tg55.board,"") and rejected(tg55.board,doc55()*2)
           and rejected(tg55.board,doc55(hole=25)),"invalid")
    import pcb_pair_chain as pc56
    def line56(x,y,a,b,l=1):
        return dict(ln55,startX=x,startY=y,endX=a,endY=b,layerId=l)
    one56 = [line56(0,0,3,4),line56(6,8,3,4,2)]
    hole56 = {("USB",30000,40000,10000,20000):1}
    res56 = pc56.chain(one56,hole56,"USB")
    record("V61A","反向折线与普通过孔",abs(res56["length_mm"]-.254)<1e-9 and
           res56["vias_mil"]==[[3,4]],"chain")
    def bad56(lines):
        return rejected(pc56.chain,lines,{},"USB")
    a56=line56(0,0,10,0)
    record("V61B","断段、支路与跨层断孔",bad56(one56) and
           bad56([a56,line56(10,0,20,0),line56(10,0,10,1)]) and
           bad56([a56,line56(11,0,12,0)]),"disconnect")
    record("V61C","重复、折返与内部交点",all(bad56([a56,b]) for b in
           [a56,line56(10,0,3,0),line56(5,-2,5,2)]) and
           pc56.crosses((0,0),(8,0),(4,-1),(4,1)),"overlap")
    record("V61D","孤环和不匹配孔",bad56([a56,line56(20,0,25,0),line56(25,0,25,5),
           line56(25,5,20,0)]) and rejected(pc56.chain,[a56],hole56,"USB"),"island")
    record("V61E","空网、同网、缺网拦截",rejected(pc56.measure,"","P","P")
           and rejected(pc56.measure,"","","N") and rejected(pc56.chain,[a56],{},"N"),"net")
    if "--live" in sys.argv:
        test_live()
    fails = [r for r in RESULTS if not r[2]]
    for tid, name, ok, detail in RESULTS:
        print(f"{'PASS' if ok else 'FAIL'}  {tid:<10} {name}" + (f"  ← {detail}" if (not ok and detail) else ""))
    print(f"\n共 {len(RESULTS)} 项，通过 {len(RESULTS) - len(fails)}，失败 {len(fails)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
