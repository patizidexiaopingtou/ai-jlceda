#!/usr/bin/env python3
"""嘉立创 EDA 专业版单页原理图导线结构检查，离线读取 .esch2。

对照有效导线和分组，报告仅剩删除记录、端点组冲突和重复标注等复核项。
退出码 0 表示无缺失或空导线组，仍需结合网表和 ERC 判断复核项。
退出码 1 表示导线组结构异常，2 表示输入缺失或无法解析。
"""
import argparse
from bisect import bisect_left, bisect_right
from collections import defaultdict
import json
import math
from pathlib import Path


def geometry(lines):
    """Report endpoint evidence without treating a crossing as a junction."""
    graphs = defaultdict(lambda: defaultdict(set))
    axes = (defaultdict(set), defaultdict(set))
    spans, zero = [], []
    for key, seg in lines.items():
        group = seg.get("lineGroup")
        if not group:
            continue
        a, b = [(seg[k + "X"], seg[k + "Y"]) for k in ("start", "end")]
        if a == b:
            zero.append(key)
        graph = graphs[group]
        graph[a].add(b)
        graph[b].add(a)
        for i in (0, 1):
            for point in (a, b):
                axes[i][point[i]].add(point[1-i])
            if a[i] == b[i]:
                lo, hi = sorted((a[1-i], b[1-i]))
                spans.append((key, i, a[i], lo, hi))
    split = {}
    for group, graph in graphs.items():
        unseen = set(graph)
        count = 0
        while unseen:
            count += 1
            stack = [unseen.pop()]
            while stack:
                fresh = graph[stack.pop()] & unseen
                unseen.difference_update(fresh)
                stack.extend(fresh)
        if count > 1:
            split[group] = count
    interior = []
    ordered = [{k: sorted(v) for k, v in axis.items()} for axis in axes]
    for key, i, fixed, lo, hi in spans:
        values = ordered[i][fixed]
        for x in values[bisect_right(values, lo):bisect_left(values, hi)]:
            interior.append(dict(line=key, xy=[x, fixed] if i else [fixed, x]))
    return dict(zero_length=sorted(zero), endpoint_components=split,
                interior_endpoints=interior)


def check(source):
    page = None
    items = defaultdict(dict)
    deleted = 0
    for row in source.splitlines():
        if not row.strip():
            continue
        head, separator, body = row.partition("||")
        if not separator or not body.endswith("|"):
            raise ValueError("Malformed source line")
        h = json.loads(head)
        kind = h["type"]
        data = json.loads(body[:-1]) if body != "|" else None
        if kind == "DOCHEAD":
            if page or not data or data.get("docType") != "SCH_PAGE":
                raise ValueError("Expected one SCH_PAGE")
            page = data["uuid"]
        elif kind in ("WIRE", "LINE", "ATTR"):
            key = h["id"]
            if data is None:
                items[kind].pop(key, None)
                deleted += int(kind == "LINE")
            else:
                items[kind][key] = data
    if not page:
        raise ValueError("Missing page UUID")
    groups = set(items["WIRE"])
    attached = set()
    ends = defaultdict(set)
    for seg in items["LINE"].values():
        group = seg.get("lineGroup")
        if not group:
            continue
        attached.add(group)
        for prefix in ("start", "end"):
            pos = (seg[prefix + "X"], seg[prefix + "Y"])
            if not all(math.isfinite(x) for x in pos):
                raise ValueError("Invalid endpoint")
            ends[pos].add(group)
    attrs = defaultdict(list)
    for a in items["ATTR"].values():
        if a.get("parentId") in groups:
            attrs[a["parentId"]].append(a.get("key"))
    errors = {"missing_wire": sorted(attached - groups),
              "empty_wire": sorted(groups - attached)}
    review = {
        "separate_groups_at_endpoint": [
            {"xy": list(pos), "groups": sorted(gs)}
            for pos, gs in sorted(ends.items()) if len(gs) > 1],
        "duplicate_net_attr": sorted(g for g in groups if attrs[g].count("NET") > 1),
        "no_wire_attrs": sorted(g for g in groups if not attrs[g]),
        "only_deleted_lines": bool(deleted and not attached),
    }
    review.update(geometry(items["LINE"]))
    return dict(uuid=page, active_lines=len(items["LINE"]), deleted_lines=deleted,
                wires=len(groups), errors=errors, review=review)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("page", type=Path)
    args = parser.parse_args()
    try:
        result = check(args.page.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 2
    print(json.dumps(result, indent=2))
    return int(any(result["errors"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
