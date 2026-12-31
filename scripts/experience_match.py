#!/usr/bin/env python3
"""Built-in experience matcher for ai-jlceda 0.65.

The experience catalog is embedded in this module. ``match`` returns
verification-only suggestions ranked by keyword score; ties keep catalog order.
"""

import argparse
import json
import re
import sys
import unicodedata

_NON_TOKEN_RE = re.compile(r"[^0-9a-z\u4e00-\u9fff]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_CJK_SPACE_RE = re.compile(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])")


def _normalize(value):
    value = unicodedata.normalize("NFKC", value).casefold()
    value = _NON_TOKEN_RE.sub(" ", value)
    value = " ".join(value.split())
    # Chinese queries are often typed with spaces between words.
    return _CJK_SPACE_RE.sub("", value)


def _compile_pattern(pattern):
    normalized = _normalize(pattern)
    if not normalized:
        raise ValueError("empty pattern in built-in catalog")
    pieces = normalized.split()
    if _CJK_RE.search(normalized):
        body = r"\s*".join(re.escape(piece) for piece in pieces)
    else:
        body = r"\s+".join(re.escape(piece) for piece in pieces)
    if normalized[0].isascii() and normalized[0].isalnum():
        body = r"(?<![0-9a-z])" + body
    if normalized[-1].isascii() and normalized[-1].isalnum():
        body = body + r"(?![0-9a-z])"
    return re.compile(body)


_RAW_CATALOG = (
    {
        "id": "shorter_trace_reference_loss",
        "title": "采样线缩短后对层参考覆盖下降",
        "action": "建议在同一版重铺铜上逐段叠看回流，复核对层普通线能否让路。优先检查采样器件朝向和回流缺口。",
        "evidence": "保存各段长度、对层接地覆盖、最长缺口和接地连通证据。仅缩短线长不能通过该项。",
        "threshold": 500,
        "patterns": (("参考覆盖下降", 550), ("线短了回流变差", 550), ("采样线", 260), ("回流缺口", 270)),
    },
    {
        "id": "schematic_empty_pcb_connected",
        "title": "原理图脚空网而 PCB 已接通",
        "action": "建议按真实位号和脚号对照原理图、板端与独立设计意图，先复核旋转后的锚点。禁止整板覆盖。",
        "evidence": "对照修复前后逐脚差异、重开后的网表和原生 ERC，另列允许变化的脚。",
        "threshold": 500,
        "patterns": (("原理图空网", 520), ("原理图漏接", 300), ("PCB已接通", 250), ("板端有网", 250)),
    },
    {
        "id": "cosmetic_change_wrong_baseline",
        "title": "美化前后的网表比较选错基准",
        "action": "建议先核对实际打开的页和修改前快照，按脚比较网名和连接分组。遇到差异先保留现场。",
        "evidence": "记录工程与页标识、改前快照及重开后的逐脚差异。文件名中的版本号不能单独作证。",
        "threshold": 500,
        "patterns": (("美化后网表变化", 550), ("纯排版", 260), ("基准版本", 260)),
    },
    {
        "id": "dfm_fromhandle_timeout",
        "title": "DFM FromHandle COM 0x80131505 超时",
        "action": (
            "建议先核对 DFM 日志中的 HRESULT、FromHandle 调用栈与超时记录，"
            "并在隔离环境中复现一次查询以确认触发条件；仅做只读验证，由人工判断后续处理。"
        ),
        "evidence": (
            "DFM 日志出现 0x80131505 或 FromHandle 超时堆栈，且同一查询可稳定复现；"
            "记录时间、输入与调用链。"
        ),
        "threshold": 450,
        "patterns": (
            ("fromhandle", 550),
            ("from handle", 550),
            ("0x80131505", 500),
            ("80131505", 500),
            ("dfm", 150),
            ("com", 75),
            ("timeout", 75),
            ("timed out", 75),
            ("time out", 75),
            ("超时", 75),
            ("卡死", 75),
            ("无响应", 75),
            ("卡住", 75),
        ),
    },
    {
        "id": "pth_ar_nonplated_mounting_hole",
        "title": "pth_ar 非金属化安装孔核验",
        "action": (
            "建议核对安装孔的钻孔属性、镀铜设置、焊盘定义及 pth_ar 规则适用范围，"
            "确认该孔是否为非金属化安装孔；将结果交由人工复核，不直接改动检查结论。"
        ),
        "evidence": (
            "安装孔属性标记为非金属化（NPTH），且报错项确实指向该孔的 pth_ar 检查；"
            "保留属性与规则截图或日志。"
        ),
        "threshold": 450,
        "patterns": (
            ("pth ar", 500),
            ("pth annular ring", 500),
            ("非金属化安装孔", 500),
            ("安装孔非金属化", 500),
            ("非金属化孔", 250),
            ("非金属化", 225),
            ("安装孔", 225),
            ("npth mounting hole", 500),
            ("non plated mounting hole", 500),
            ("nonplated mounting hole", 500),
            ("unplated mounting hole", 500),
            ("npth hole", 450),
            ("non plated hole", 450),
            ("nonplated hole", 450),
            ("unplated hole", 450),
            ("npth", 250),
            ("mounting hole", 200),
            ("annular ring", 200),
            ("焊环", 200),
            ("环宽", 150),
            ("pth", 150),
        ),
    },
    {
        "id": "solder_mask_opening_reopen_rollback",
        "title": "开窗重开回退",
        "action": (
            "建议先在副本中对比开窗前后的阻焊层、开窗尺寸位置与 Gerber 输出，"
            "复现重开后的回退行为并核对影响范围，再由人工确认是否回退。"
        ),
        "evidence": (
            "重开后阻焊开窗或 Gerber 结果与修改前基线不一致，且回退前后差异可重复对照；"
            "记录版本与操作步骤。"
        ),
        "threshold": 500,
        "patterns": (
            ("开窗重开回退", 600),
            ("开窗重开", 500),
            ("重开回退", 500),
            ("开窗回退", 450),
            ("开窗重新打开", 450),
            ("重新打开回退", 450),
            ("回退开窗", 450),
            ("阻焊开窗", 200),
            ("阻焊", 100),
            ("开窗", 100),
            ("重开", 150),
            ("重新打开", 150),
            ("回退", 150),
            ("reopen fallback", 450),
            ("opening rollback", 450),
            ("reopen rollback", 450),
            ("solder mask opening", 200),
            ("solder mask window", 250),
            ("solder mask", 100),
            ("mask opening", 100),
            ("opening", 50),
            ("reopen", 200),
            ("re open", 200),
            ("rollback", 150),
            ("fallback", 150),
        ),
    },
    {
        "id": "delete_residual_trace",
        "title": "删除残线",
        "action": (
            "建议结合铜层视图、网络表与版本差异确认残线的所属网络和端点，"
            "评估删除范围对有效走线的影响，并在副本中运行 DRC/连通性核验；由人工决定是否清理。"
        ),
        "evidence": (
            "待清理线段呈悬空或多余铜特征，删除前后网络表与 DRC 对比显示其余走线连通性不变；"
            "保留差异记录。"
        ),
        "threshold": 450,
        "patterns": (
            ("删除残线", 600),
            ("残线", 450),
            ("多余走线", 450),
            ("多余线段", 450),
            ("悬空走线", 450),
            ("悬空线", 350),
            ("剩余走线", 350),
            ("残铜", 250),
            ("residual trace", 500),
            ("residual traces", 500),
            ("residual track", 500),
            ("residual tracks", 500),
            ("residual copper", 450),
            ("stray trace", 450),
            ("stray traces", 450),
            ("leftover trace", 450),
            ("leftover traces", 450),
            ("dangling trace", 450),
            ("dangling traces", 450),
            ("redundant trace", 450),
            ("redundant traces", 450),
        ),
    },
    {
        "id": "pcbnetlist_multi_board_order",
        "title": "pcbNetlist 多板顺序",
        "action": (
            "建议按项目板序核对 pcbNetlist 输出中各板名称、顺序和网络归属，"
            "并与原理图或网表逐板对照，确认是否存在跨板错配；由人工确认正确板序。"
        ),
        "evidence": (
            "pcbNetlist 返回的多板条目顺序与工程板序或预期清单不一致，"
            "且各板网络归属可通过逐板对照定位差异。"
        ),
        "threshold": 450,
        "patterns": (
            ("pcbnetlist", 500),
            ("pcb netlist", 450),
            ("多板顺序", 500),
            ("多板网表", 450),
            ("网表顺序", 300),
            ("多板", 250),
            ("网表", 100),
            ("顺序", 150),
            ("板序", 150),
            ("multi board order", 500),
            ("multi board ordering", 500),
            ("multiple board order", 500),
            ("multiple boards order", 500),
            ("multiple board ordering", 500),
            ("multiple boards ordering", 500),
            ("multi board netlist", 450),
            ("netlist order", 300),
            ("netlist ordering", 300),
            ("netlist sequence", 300),
            ("board sequence", 300),
            ("board order", 250),
            ("board ordering", 250),
            ("multi board", 250),
            ("multiple boards", 250),
        ),
    },
    {
        "id": "gerber_aperture_numbering",
        "title": "Gerber 光圈编号",
        "action": (
            "建议对照 Gerber 文件中的 D 码定义、光圈表与各层图形，"
            "检查光圈编号是否重复、跳号或与孔径或形状映射错位，并用独立查看器人工复核。"
        ),
        "evidence": (
            "Gerber 内 D10/D11 等 D 码与光圈表映射不一致，或不同文件或图层的光圈编号冲突；"
            "保存原始文件与对照结果。"
        ),
        "threshold": 450,
        "patterns": (
            ("光圈编号", 500),
            ("光圈序号", 450),
            ("光圈重号", 500),
            ("光圈号", 350),
            ("光圈", 150),
            ("编号", 50),
            ("aperture numbering", 500),
            ("aperture number", 450),
            ("aperture numbers", 450),
            ("aperture id", 450),
            ("aperture ids", 450),
            ("aperture code", 450),
            ("aperture codes", 450),
            ("d code", 300),
            ("d codes", 300),
            ("gerber", 150),
            ("aperture", 150),
            ("numbering", 150),
        ),
    },
    {
        "id": "dfm_secondary_model_duplicate_retrieval",
        "title": "DFM 副模型重复检索",
        "action": (
            "建议核对 DFM 副模型的检索键、输入文件和规则集，比较首次与重复检索的返回条目、"
            "日志和耗时，确认是否发生重复调用或缓存未命中；在隔离环境验证，不修改原始工程。"
        ),
        "evidence": (
            "同一输入多次检索返回相同的副模型条目或出现重复调用记录，"
            "日志中的检索键或缓存状态可解释重复来源。"
        ),
        "threshold": 500,
        "patterns": (
            ("dfm", 150),
            ("副模型", 350),
            ("重复检索", 300),
            ("重复查询", 300),
            ("重复调用", 300),
            ("重复请求", 300),
            ("重复搜索", 300),
            ("重复命中", 200),
            ("重复", 50),
            ("检索", 50),
            ("secondary model", 350),
            ("duplicate retrieval", 300),
            ("duplicate search", 300),
            ("duplicate query", 300),
            ("duplicate lookup", 300),
            ("duplicate call", 300),
            ("duplicate request", 300),
            ("repeated retrieval", 300),
            ("repeated search", 300),
            ("repeated query", 300),
            ("duplicate", 50),
            ("retrieval", 50),
        ),
    },
)

_CATALOG = tuple(
    {
        "id": spec["id"],
        "title": spec["title"],
        "action": spec["action"],
        "evidence": spec["evidence"],
        "threshold": spec["threshold"],
        "patterns": tuple(
            (_compile_pattern(pattern), weight)
            for pattern, weight in spec["patterns"]
        ),
    }
    for spec in _RAW_CATALOG
)

_PUBLIC_FIELDS = ("id", "title", "action", "evidence")


def match(text, *, limit=3):
    """Return up to ``limit`` matching experiences for ``text``.

    Ordering is by descending keyword score, with ties kept in catalog order.
    Empty, whitespace-only, or unrelated text returns an empty list.
    """
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError("limit must be an integer")
    if limit < 0:
        raise ValueError("limit must be non-negative")
    if not isinstance(text, str):
        raise TypeError("text must be a string")

    normalized = _normalize(text)
    if not normalized or limit == 0:
        return []

    ranked = []
    for order, entry in enumerate(_CATALOG):
        score = 0  # All keyword weights and thresholds use integer hundredths.
        for regex, weight in entry["patterns"]:
            if regex.search(normalized):
                score += weight
        if score >= entry["threshold"]:
            ranked.append((-score, order, entry))
    ranked.sort(key=lambda row: (row[0], row[1]))

    return [
        {field: entry[field] for field in _PUBLIC_FIELDS}
        for _, _, entry in ranked[:limit]
    ]


def _emit_json(stream, payload):
    data = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
    buffer = getattr(stream, "buffer", None)
    if buffer is None:
        stream.write(data.decode("utf-8"))
        stream.flush()
    else:
        buffer.write(data)
        buffer.flush()


class _JsonErrorParser(argparse.ArgumentParser):
    def error(self, message):
        _emit_json(sys.stderr, {"error": message})
        self.exit(2)


def _build_parser():
    parser = _JsonErrorParser(
        description="Match Chinese or English text against built-in ai-jlceda experiences."
    )
    parser.add_argument("text", help="query text")
    parser.add_argument("--limit", type=int, default=3, help="maximum results (default: 3)")
    return parser


def main(argv=None):
    args = _build_parser().parse_args(argv)
    try:
        results = match(args.text, limit=args.limit)
    except (TypeError, ValueError) as exc:
        _emit_json(sys.stderr, {"error": str(exc)})
        return 2
    _emit_json(sys.stdout, results)
    return 0


if __name__ == "__main__":
    sys.exit(main())
