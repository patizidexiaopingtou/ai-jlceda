#!/usr/bin/env python3
"""Read-only native document comparison. Exit 0 exact target, 1 unchanged or drift, 2 invalid evidence."""
import argparse
import hashlib
import json
from pathlib import Path


def stable(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def snapshot(path):
    raw = Path(path).read_bytes()
    text = raw.decode("utf-8-sig")
    if "\ufffd" in text:
        raise ValueError("damaged UTF-8 readback")
    head = None
    data = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        left, sep, right = line.partition("||")
        if not sep:
            raise ValueError("record separator missing")
        rec = json.loads(left)
        value = json.loads(right[:-1] if right.endswith("|") else right)
        kind = rec["type"]
        if not kind or not isinstance(kind, str):
            raise ValueError("bad record type")
        if kind == "DOCHEAD":
            if head or data or not value["uuid"] or not value["docType"]:
                raise ValueError("expected one leading DOCHEAD")
            head = (value["uuid"], value["docType"])
            continue
        key = (kind, stable(rec["id"]))
        if key in data or rec["id"] is None or value is None:
            raise ValueError("duplicate ID or tombstone, provide live snapshots")
        data[key] = stable([{k: v for k, v in rec.items() if k != "ticket"}, value])
    if not head or not data:
        raise ValueError("empty document")
    return head, data, hashlib.sha256(raw).hexdigest()


def compare(before, target, observed):
    states = [snapshot(p) for p in (before, target, observed)]
    if len({s[0] for s in states}) != 1:
        raise ValueError("document identity mismatch")
    old, wanted, live = [s[1] for s in states]
    if old == wanted:
        raise ValueError("target contains no change")
    mismatch = [{"type": k[0], "id": json.loads(k[1]),
                 "change": "extra" if k not in wanted else "missing" if k not in live else "modified"}
                for k in sorted(set(wanted) | set(live)) if wanted.get(k) != live.get(k)]
    return {"document": states[0][0], "sha256": dict(zip(("before", "target", "observed"), [s[2] for s in states])),
            "status": "TARGET" if not mismatch else "UNCHANGED" if old == live else "DRIFT",
            "mismatches": mismatch}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("before", "target", "observed"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    try:
        result = compare(args.before, args.target, args.observed)
    except (ValueError, KeyError, TypeError, OSError, AttributeError) as exc:
        print(json.dumps({"status": "INVALID", "error": str(exc)}))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(result["status"] != "TARGET")


if __name__ == "__main__":
    raise SystemExit(main())
