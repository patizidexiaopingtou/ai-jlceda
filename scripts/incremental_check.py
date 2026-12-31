#!/usr/bin/env python3
"""增量校验规划器：按分类摘要变化与上一轮明确通过项，安全决定重跑哪些检查。

依赖映射（变化字段 -> 受影响检查）：
  schematic: erc, sync, bom
  bom:       sync, bom, cpl, dfm
  placement: sync, drc, copper, mask, silk, dfm, cpl
  routing:   sync, drc, copper, mask, dfm
  copper:    drc, copper, mask, dfm
  mask:      drc, mask, silk, dfm
  silk:      drc, silk, dfm
  outline:   drc, copper, mask, silk, dfm, cpl
  drill:     drc, copper, mask, dfm

缺字段或字段无效、未知变化、工具版本或规则摘要变化、final=True 时一律全检；
只有 previous["passed"] 中明确列出且不受变化影响的检查才允许复用。
"""
import argparse
import json
import sys

ALL_CHECKS = (
    "erc", "sync", "drc", "copper", "mask",
    "silk", "dfm", "bom", "cpl",
)
CATEGORY_FIELDS = (
    "schematic", "bom", "placement", "routing", "copper",
    "mask", "silk", "outline", "drill",
)
META_FIELDS = ("tool", "rules")
CHECK_SET = frozenset(ALL_CHECKS)
REQUIRED_COMMON = META_FIELDS + CATEGORY_FIELDS
REQUIRED_PREVIOUS = REQUIRED_COMMON + ("passed",)

AFFECTED_CHECKS = {
    "schematic": frozenset(("erc", "sync", "bom")),
    "bom": frozenset(("sync", "dfm", "bom", "cpl")),
    "placement": frozenset(
        ("sync", "drc", "copper", "mask", "silk", "dfm", "cpl")
    ),
    "routing": frozenset(("sync", "drc", "copper", "mask", "dfm")),
    "copper": frozenset(("drc", "copper", "mask", "dfm")),
    "mask": frozenset(("drc", "mask", "silk", "dfm")),
    "silk": frozenset(("drc", "silk", "dfm")),
    "outline": frozenset(("drc", "copper", "mask", "silk", "dfm", "cpl")),
    "drill": frozenset(("drc", "copper", "mask", "dfm")),
}


def _ordered(names):
    wanted = set(names)
    return [name for name in ALL_CHECKS if name in wanted]


def _full_check(reason):
    return {
        "checks": list(ALL_CHECKS),
        "reused": [],
        "reason": reason,
    }


def _is_nonempty_text(value):
    return isinstance(value, str) and bool(value.strip())


def _input_problems(previous, current):
    problems = []
    for label, data, required in (
        ("previous", previous, REQUIRED_PREVIOUS),
        ("current", current, REQUIRED_COMMON),
    ):
        missing = [name for name in required if name not in data]
        if missing:
            problems.append("%s 缺少字段：%s" % (label, ",".join(missing)))
        invalid = [
            name for name in REQUIRED_COMMON
            if name in data and not _is_nonempty_text(data[name])
        ]
        if invalid:
            problems.append(
                "%s 字段须为非空字符串：%s" % (label, ",".join(invalid))
            )
        if (
            label == "previous"
            and "passed" in data
            and not isinstance(data["passed"], list)
        ):
            problems.append("previous.passed 须为列表")
    return problems


def _unknown_changes(previous, current):
    previous_known = set(REQUIRED_PREVIOUS)
    current_known = set(REQUIRED_COMMON)
    previous_extra = {
        key: value for key, value in previous.items()
        if key not in previous_known
    }
    current_extra = {
        key: value for key, value in current.items()
        if key not in current_known
    }
    keys = sorted(
        set(previous_extra) | set(current_extra), key=lambda key: str(key)
    )
    return [
        key for key in keys
        if key not in previous_extra
        or key not in current_extra
        or previous_extra[key] != current_extra[key]
    ]


def plan(previous, current, *, final=False):
    """返回 {"checks": [...], "reused": [...], "reason": 中文说明}。"""
    if not isinstance(previous, dict):
        raise TypeError("previous 必须是扁平 dict")
    if not isinstance(current, dict):
        raise TypeError("current 必须是扁平 dict")

    if final:
        return _full_check("final=True，执行全量检查")

    problems = _input_problems(previous, current)
    if problems:
        return _full_check(
            "；".join(problems) + "；为安全起见执行全量检查"
        )

    meta_changed = [
        name for name in META_FIELDS
        if previous[name] != current[name]
    ]
    unknown_changed = _unknown_changes(previous, current)
    changed = [
        name for name in CATEGORY_FIELDS
        if previous[name] != current[name]
    ]
    unmapped = [name for name in changed if name not in AFFECTED_CHECKS]

    full_reasons = []
    if meta_changed:
        full_reasons.append(
            "工具版本或规则摘要变化：" + ",".join(meta_changed)
        )
    if unknown_changed:
        full_reasons.append(
            "未知变化：" + ",".join(str(name) for name in unknown_changed)
        )
    if unmapped:
        full_reasons.append("未映射的分类变化：" + ",".join(unmapped))
    if full_reasons:
        return _full_check(
            "；".join(full_reasons) + "；为安全起见执行全量检查"
        )

    affected = set()
    for name in changed:
        affected.update(AFFECTED_CHECKS[name])

    explicitly_passed = {
        name for name in previous["passed"]
        if isinstance(name, str) and name in CHECK_SET
    }
    reused_set = explicitly_passed - affected
    checks = _ordered(CHECK_SET - reused_set)
    reused = _ordered(reused_set)

    if changed:
        parts = [
            "变化字段：" + ",".join(changed),
            "受影响检查：" + ",".join(_ordered(affected)),
        ]
    else:
        parts = ["分类摘要无变化"]

    if reused:
        parts.append("复用已通过检查：" + ",".join(reused))
    else:
        parts.append("无可复用的明确通过项")

    if checks:
        parts.append("未复用检查需重跑")
    else:
        parts.append("全部检查均已通过并复用，无需重跑")

    return {
        "checks": checks,
        "reused": reused,
        "reason": "；".join(parts),
    }


def _load_json(path, label):
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            value = json.load(handle)
    except OSError as exc:
        raise ValueError(
            "无法读取%s文件 %s：%s" % (label, path, exc)
        ) from exc
    except UnicodeDecodeError as exc:
        raise ValueError(
            "%s文件不是有效的 UTF-8：%s（%s）" % (label, path, exc)
        ) from exc
    except json.JSONDecodeError as exc:
        raise ValueError(
            "%s文件 JSON 解析失败：%s（%s）" % (label, path, exc)
        ) from exc
    if not isinstance(value, dict):
        raise ValueError(
            "%s文件顶层必须是 JSON 对象（dict）：%s" % (label, path)
        )
    return value


def _emit(stream, text):
    data = text.encode("utf-8")
    buffer = getattr(stream, "buffer", None)
    if buffer is not None:
        buffer.write(data)
        buffer.flush()
    else:
        stream.write(text)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Plan incremental PCB checks from summary JSON files."
    )
    parser.add_argument("previous", metavar="PREV.json", help="previous summary")
    parser.add_argument("current", metavar="CURRENT.json", help="current summary")
    parser.add_argument(
        "--final", action="store_true", help="force all checks to run"
    )
    args = parser.parse_args(argv)
    try:
        previous = _load_json(args.previous, "PREV")
        current = _load_json(args.current, "CURRENT")
        result = plan(previous, current, final=args.final)
    except (ValueError, TypeError) as exc:
        _emit(sys.stderr, "错误：%s\n" % exc)
        return 2

    _emit(sys.stdout, json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
