#!/usr/bin/env python3
"""ai-jlceda 任务路由：区分 primary、worker 与 script，并控制独占与转派。"""

import argparse
import json
import re
import sys
import unicodedata

PRIMARY = "primary"
WORKER = "worker"
SCRIPT = "script"
ALLOWED_EXPLICIT = (None, PRIMARY, WORKER)

# 风险 / 放行裁决：涉及责任与最终决定，优先由 primary 处理。
RISK_RE = re.compile(
    r"风险|放行|裁决|签核|会签|审批|批准|核准|豁免|"
    r"投产决定|是否投产|能否投产|投产批准|"
    r"\b(?:risk|risks)\b|"
    r"\brelease\s+(?:decision|adjudication|approval|readiness|gate|judg(?:e)?ment|sign-?off)\b|"
    r"\b(?:decid\w*|decision|determin\w*|determination|judg\w*|judgment|verdict|"
    r"adjudicat\w*|approv\w*|authori[sz]\w*|sign-?off|gate)\b.{0,25}\brelease\w*\b|"
    r"\brelease\w*\b.{0,25}\b(?:decid\w*|decision|determin\w*|determination|judg\w*|"
    r"judgment|verdict|adjudicat\w*|approv\w*|sign-?off|gate)\b|"
    r"\bwhether\s+to\s+release\b|"
    r"\b(?:should|shall|can|could|may|must)\s+(?:we\s+|i\s+|it\s+)?(?:be\s+)?release\w*\b|"
    r"\bsign(?:-?off|\s+off)\b|\bwaiv\w*\b|\bgo[/ -]?no-go\b|\bgreen[- ]light\b|"
    r"\bapprov\w*\b|\badjudicat\w*\b|\bcompliance\s+(?:decision|determination|approval)\b"
)

# 在线写入 / 线上变更：双向匹配“写入动作”和“线上环境”，避免把只读在线检查误判为写入。
_ONLINE_CONTEXT_CN = r"(?:在线|线上|云端|生产环境|生产库|线上环境|服务器|数据库)"
_ONLINE_VERB_CN = (
    r"(?:写入|写回|写到|修改|更改|改动|更新|发布|提交|编辑|删除|同步|覆盖|上传|推送|部署|"
    r"保存|落库|入库|改(?!善|进|变|写|版|整))"
)
_ONLINE_CONTEXT_EN = r"(?:online|production|prod|live|cloud)"
_ONLINE_VERB_EN = (
    r"(?:write|update|edit|modify|publish|push|deploy|submit|patch|overwrite|upload|"
    r"delete|remove|save|sync)"
)
ONLINE_WRITE_RE = re.compile(
    _ONLINE_CONTEXT_CN + r".{0,8}" + _ONLINE_VERB_CN + r"|"
    + _ONLINE_VERB_CN + r".{0,8}" + _ONLINE_CONTEXT_CN + r"|"
    + r"部署上线|上线部署|发布上线|上线发布|推送到线上|写入生产|改线上|动线上|"
    + _ONLINE_CONTEXT_EN + r".{0,20}\b" + _ONLINE_VERB_EN + r"\b|"
    + _ONLINE_VERB_EN + r"\b\s+(?:the\s+)?" + _ONLINE_CONTEXT_EN + r"\b|"
    + _ONLINE_VERB_EN + r"\b.{0,25}\b(?:to|into|onto|on|in)\b.{0,12}"
    + r"\b(?:online|production|prod|live|cloud|remote|server|database)\b|"
    + r"\b(?:publish|deploy|push|upload|submit|post)\w*\b.{0,35}"
    + r"\b(?:online|production|prod|live|cloud)\b|"
    + r"\b(?:write|update|edit|modify|patch|overwrite|save|submit|upload|sync)\b.{0,35}"
    + r"\b(?:online|production|prod|live|cloud)\b"
    + r"(?!\s+(?:dfm|reports?|data|results?|summary|summaries|audits?|checks?|jobs?|logs?|files?)\b)|"
    + r"\b(?:update|modify|edit|patch|overwrite|write|delete|remove)\b.{0,20}"
    + r"\b(?:production|prod|live|online|cloud)\s+"
    + r"(?:database|db|config|configuration|system|server|records?|data|environment)\b"
)

# 复杂电路设计：只匹配设计/修改类动作；单纯解析原理图或对电路做 DFM 检查不在此列。
DESIGN_RE = re.compile(
    r"复杂电路|"
    r"(?:复杂)?电路.{0,8}(?:设计|绘制|画|布局|布线|走线|修改|更改|调整|优化|搭建|重绘)|"
    r"(?:设计|绘制|画|布局|布线|走线|修改|更改|调整|优化|搭建|重绘).{0,8}(?:复杂)?电路|"
    r"电路方案|电路架构|电路布局|电路布线|电路走线|电路优化|电路修改|电路仿真|"
    r"原理图.{0,8}(?:设计|绘制|画|修改|更改|调整|优化|布局|布线|搭建|重绘)|"
    r"(?:设计|绘制|画|修改|更改|调整|优化|布局|布线|搭建|重绘).{0,8}原理图|"
    r"pcb.{0,8}(?:设计|布局|布线|走线|绘制|画|修改|更改|调整|优化|打样|制板|重绘)|"
    r"(?:设计|绘制|画|布局|布线|走线|修改|更改|优化|重绘).{0,8}pcb|"
    r"布局布线|硬件设计|硬件方案|硬件架构|电路板设计|板级设计|"
    r"\b(?:complex\s+)?circuit\s+design(?:ing)?\b|"
    r"\b(?:design(?:ing)?|layout(?:ting)?|rout(?:e|ing)|plac(?:e|ing))\b.{0,25}"
    r"\b(?:circuit|schematic|pcb|hardware|board|layout|routing)\b|"
    r"\b(?:circuit|schematic|pcb|hardware|board)\b.{0,25}"
    r"\b(?:design|redesign|layout|routing|placement|modify|modification|edit|optimization|optimisation)\b|"
    r"\bschematic\s+(?:capture|entry|drawing|design)\b|"
    r"\bcomponent\s+selection\b|\bpart\s+selection\b"
)

# 纯确定性操作：哈希 / 校验和，以及状态、版本、进度查询。
HASH_RE = re.compile(
    r"哈希|散列值|校验和|校验码|文件指纹|指纹比对|摘要比对|"
    r"\b(?:hash(?:es|ing)?|sha-?(?:1|224|256|384|512)(?:sum)?|md5(?:sum)?|crc32|checksums?)\b"
)
STATUS_QUERY_RE = re.compile(
    r"状态查询|状态查看|状态检查|状态确认|"
    r"(?:查询|查一下|查|查看|看下|看一下|获取|确认|检查|检测|打印|显示|汇报|报告).{0,10}"
    r"(?:状态|版本号|版本|进度)|"
    r"(?:状态|版本|进度).{0,6}(?:查询|查看|是什么|是多少|如何|怎样|怎么样|是否正常|是否可用|是否一致)|"
    r"(?:文件|目录|端口|进程|服务|任务|队列|节点|工具).{0,6}"
    r"(?:是否存在|存在性|列表|清单|数量|个数|是否占用|是否运行|是否在线)|"
    r"列出.{0,8}(?:文件|目录|端口|进程|服务|任务)|"
    r"统计.{0,8}(?:行数|文件数|数量|个数|字符数|大小|字节数)|"
    r"\b(?:status|version|progress)\s+(?:query|check|lookup)\b|"
    r"\b(?:query|check|get|fetch|show|view|verify|confirm|report)\b.{0,20}"
    r"\b(?:status|version|progress)\b|"
    r"\b(?:status|version|progress)\b.{0,12}\b(?:query|check|lookup|is|of)\b|"
    r"\blist\s+(?:files|directories|ports|processes|services|tasks)\b|"
    r"\bcount\s+(?:the\s+)?(?:lines|files|characters|bytes|items)\b|"
    r"\b(?:file|directory|port|process|service|task|job)\b.{0,15}"
    r"\b(?:exists?|present|available|running|alive|online|occupied)\b"
)

# worker 默认独占：DFM / 解析 / 巡检 / 超时重试，以及批量审计、资料汇总。
DFM_RE = re.compile(
    r"(?<![a-z0-9])dfm(?![a-z0-9])|"
    r"可制造性|制造可行性|"
    r"\bdesign\s+for\s+manufactur(?:ing|ability)\b|"
    r"\bmanufactur(?:ability|ing\s+(?:check|analysis|review|readiness))\b|"
    r"(?<![a-z])(?:parse|parsing|inspect|inspection)(?![a-z])|"
    r"解析(?:报告|结果|数据|文件|日志|记录|输出)|巡检|"
    r"超时.{0,8}重试|重试.{0,8}超时"
)
TIMEOUT_EN_RE = re.compile(r"\btimeouts?\b")
RETRY_EN_RE = re.compile(r"\bretr(?:y|ies|ying|ied)\b")

BATCH_RE = re.compile(
    r"批量|审计|巡检|审核|汇总|总结|归纳|资料整理|资料收集|资料归档|归档|"
    r"整理.{0,8}(?:资料|报告|数据|清单|材料)|"
    r"(?:资料|报告|数据|清单|材料).{0,8}(?:整理|汇总|归档)|"
    r"日报|周报|月报|简报|纪要|"
    r"\b(?:batch|batches|bulk|audit(?:s|ing|ed)?|summari[sz]e[ds]?|summari[sz]ing|"
    r"summary|summaries|aggregate[ds]?|aggregating|aggregation|roundup|roll[- ]?up|"
    r"inventory|digest|recap)\b|"
    r"\b(?:collect|compile|gather|assemble)\b.{0,25}"
    r"\b(?:materials?|reports?|data|documents?|notes?)\b"
)


# 仅移除“不要/禁止 + 明确指向关键动作”的否定约束，避免把“不要忽略风险”这类双重否定误删。
_NEGATED_CRITICAL_CN_RE = re.compile(
    r"(?:不要|不得|禁止|请勿|无需|不需要|不用|不做|不进行|不执行|不涉及|不包含|不含|切勿|严禁|勿|别)"
    r"(?:(?:再|任何|相关|额外|这|该|把|将|对|向|往|到|至|在|的|直接|"
    r"修改|改动|编辑|更新|发布|部署|写入|写回|提交|删除|覆盖|同步|上传|推送|"
    r"执行|实施|进行|使用|采用|启用|做|涉及|包含))*"
    r"(?=(?:在线|线上|云端|服务器|数据库|生产|风险|放行|裁决|审批|批准|签核|豁免|投产|"
    r"复杂电路|电路|原理图|pcb|硬件|布局布线))"
    r"[^，。；;,.!?\n但只仅的并且而直接改为同时然后]*"
)


def _result(owner, reason, assigned):
    """非 primary 路由为独占；已受派时取消 handoff，禁止递归转派。"""
    exclusive = owner != PRIMARY
    return {
        "owner": owner,
        "reason": reason,
        "exclusive": exclusive,
        "handoff": exclusive and not assigned,
    }


def _script(reason, assigned):
    if assigned:
        reason = "任务已受派，不再递归派发；" + reason
    return _result(SCRIPT, reason, assigned)


def route(task, *, assigned=False, explicit=None):
    """返回 {"owner", "reason", "exclusive", "handoff"}，不解析任务文本中的授权声明。"""
    if not isinstance(task, str):
        raise TypeError("task 必须是字符串")
    if not isinstance(assigned, bool):
        raise TypeError("assigned 必须是布尔值")
    if explicit not in ALLOWED_EXPLICIT:
        raise ValueError("explicit 只能是 None、'primary' 或 'worker'")

    text = unicodedata.normalize("NFKC", task).strip().lower()

    # explicit 是唯一的显式授权来源；任务文本中的“指定 primary/worker”等字样一律不采信。
    if explicit == PRIMARY:
        return _result(PRIMARY, "用户明确指定由 primary 处理，不转派。", assigned)
    if explicit == WORKER:
        if assigned:
            reason = "用户明确指定 worker；任务已受派给副模型，由 worker 独占处理且不得递归派发。"
        else:
            reason = "用户明确指定由 worker 独占处理，主模型不接管。"
        return _result(WORKER, reason, assigned)

    # 关键责任与线上写入始终优先于 DFM / 批量 / 汇总等信号；明确的否定约束不视作执行动作。
    critical_text = _NEGATED_CRITICAL_CN_RE.sub(" ", text)
    if RISK_RE.search(critical_text):
        return _result(PRIMARY, "涉及风险或放行裁决，必须由 primary 处理，即使包含 DFM 字样。", assigned)
    if ONLINE_WRITE_RE.search(critical_text):
        return _result(PRIMARY, "涉及在线写入或线上变更，必须由 primary 处理，即使包含 DFM 字样。", assigned)
    if DESIGN_RE.search(critical_text):
        return _result(PRIMARY, "属于复杂电路设计任务，必须由 primary 处理，即使包含 DFM 字样。", assigned)

    # 纯确定性操作交给 script；DFM 字样本身不改变这一类路由。
    if HASH_RE.search(text):
        return _script("识别到哈希比对或校验和类纯确定性操作，交由 script 独占执行。", assigned)
    if STATUS_QUERY_RE.search(text):
        return _script("识别到状态、版本或进度查询类纯确定性操作，交由 script 独占执行。", assigned)

    if DFM_RE.search(text) or (TIMEOUT_EN_RE.search(text) and RETRY_EN_RE.search(text)):
        if assigned:
            reason = "任务已受派给 worker，DFM、解析、巡检或超时重试类任务由 worker 独占处理，不得递归派发。"
        else:
            reason = "识别到 DFM、dfm.run、parse、inspect 或超时重试类任务，默认由 worker 独占处理，主模型不接管。"
        return _result(WORKER, reason, assigned)

    if BATCH_RE.search(text):
        if assigned:
            reason = "任务已受派给 worker，批量审计或资料汇总类任务由 worker 独占处理，不得递归派发。"
        else:
            reason = "识别到批量审计或资料汇总类任务，默认由 worker 独占处理，主模型不接管。"
        return _result(WORKER, reason, assigned)

    return _result(PRIMARY, "未识别到明确的 worker 或 script 路由信号，按保守策略由 primary 处理。", assigned)


def _parse_explicit(value):
    if value not in (PRIMARY, WORKER):
        raise argparse.ArgumentTypeError("explicit 只能是 primary 或 worker")
    return value


def _configure_utf8(stream):
    """CLI 输出固定为 UTF-8/LF；不支持 reconfigure 的流保持原样。"""
    try:
        stream.reconfigure(encoding="utf-8", newline="\n")
    except (AttributeError, ValueError, OSError):
        pass


def build_parser():
    parser = argparse.ArgumentParser(description="ai-jlceda 任务路由，输出 JSON 结果")
    parser.add_argument("task", help="待路由的任务文本")
    parser.add_argument(
        "--assigned",
        action="store_true",
        help="任务已受派给副模型，禁止 worker 递归派发并将 handoff 置为 false",
    )
    parser.add_argument(
        "--explicit",
        type=_parse_explicit,
        default=None,
        metavar="{primary,worker}",
        help="用户明确指定的处理方（不从任务文本推断）",
    )
    return parser


def main(argv=None):
    _configure_utf8(sys.stdout)
    _configure_utf8(sys.stderr)
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = route(args.task, assigned=args.assigned, explicit=args.explicit)
    except (TypeError, ValueError) as exc:
        print("参数错误：{}".format(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
