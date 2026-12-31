#!/usr/bin/env python3
"""离线核对同一原理图网表中的引脚分组，例如跨页继电器线圈与触点。

输入为原理图网表或单板 schNetlist 记录和独立编写的分组 JSON。
组内同网、组间异网。可指定 net 锚定名称，exact 排除未声明的引脚。
退出码 0 为声明范围相符，1 为连接违例，2 为输入错误或证据不足。
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path


def unique(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("重复 JSON 键 " + key)
        out[key] = value
    return out


def text(value):
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def index(raw):
    if not isinstance(raw, dict):
        raise ValueError("需要单个原理图网表")
    if "schNetlist" in raw and "components" in raw:
        raise ValueError("输入包含两个网表来源")
    raw = raw.get("schNetlist", raw)
    if isinstance(raw, str):
        raw = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(raw, dict) or not isinstance(raw.get("components"), dict):
        raise ValueError("缺少原理图 components")
    refs, pins = set(), {}
    for comp in raw["components"].values():
        ref = comp["props"]["Designator"]
        if not text(ref) or ref in refs:
            raise ValueError("位号缺失或重复 " + str(ref))
        refs.add(ref)
        for number, item in comp["pinInfoMap"].items():
            if not text(number):
                raise ValueError("缺少引脚编号")
            pin = ref + "." + number
            net = item.get("net")
            if pin in pins or (net not in (None, "") and not text(net)):
                raise ValueError("引脚不唯一或网络字段无效 " + pin)
            pins[pin] = net
    return pins


def check(raw, groups):
    pins = index(raw)
    if not isinstance(groups, dict) or not groups:
        raise ValueError("需要非空分组对象")
    members, owners = defaultdict(set), defaultdict(set)
    for pin, net in pins.items():
        if net:
            members[net].add(pin)
    errors, seen, names = [], set(), set()
    for role, rule in groups.items():
        if not text(role) or not isinstance(rule, dict) or set(rule) - {"pins", "net", "exact"}:
            raise ValueError("未知分组或字段 " + str(role))
        pp = rule.get("pins")
        expected = rule.get("net")
        exact = rule.get("exact", False)
        if ("net" in rule and not text(expected)) or not isinstance(exact, bool):
            raise ValueError("net 或 exact 无效 " + role)
        if not isinstance(pp, list) or not pp or not all(text(p) for p in pp):
            raise ValueError("pins 须为非空引脚列表 " + role)
        if len(pp) == 1 and not expected and len(groups) == 1 and not exact:
            raise ValueError("单个引脚需要网名或其他对照组")
        if len(set(pp)) != len(pp) or seen.intersection(pp) or (expected and expected in names):
            raise ValueError("重复引脚或同一网名拆成多组 " + role)
        seen.update(pp)
        names.add(expected)
        unknown = sorted(set(pp) - pins.keys())
        if unknown:
            raise ValueError("网表缺少引脚 " + ", ".join(unknown))
        actual = {p: pins[p] for p in pp}
        nets = set(actual.values())
        for net in nets:
            if net:
                owners[net].add(role)
        if len(nets) != 1 or not all(nets) or (expected and expected not in nets):
            errors.append(dict(group=role, issue="connection", expected=expected, actual=actual))
        elif exact:
            extra = sorted(members[pins[pp[0]]] - set(pp))
            if extra:
                errors.append(dict(group=role, issue="extra_pins", pins=extra))
    for net, roles in sorted(owners.items()):
        if len(roles) > 1:
            errors.append(dict(issue="shared_net", net=net, groups=sorted(roles)))
    return dict(groups=len(groups), checked_pins=len(seen), errors=errors)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("netlist", type=Path)
    ap.add_argument("groups", type=Path)
    args = ap.parse_args()
    try:
        result = check(*(json.loads(f.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
                         for f in (args.netlist, args.groups)))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 2
    print(json.dumps(result, indent=2))
    return int(bool(result["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
