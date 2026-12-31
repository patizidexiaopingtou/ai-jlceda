#!/usr/bin/env python3
"""result_guard.py 的自检：有效证据、BLOCK 完整证据与主要篡改负例。"""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))

import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import result_guard

SCALARS = ("overall", "core_red_count", "silk_red_count",
           "advisory_red_count", "warn_count")
BASES = ("core_red", "silk_red", "advisory_red")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2),
                          encoding="utf-8")


def default_report(mode, overall):
    if mode == "inspect":
        return {"results": {"U1": {"items": [{"category": "demo"}]}}}
    failing = overall == "BLOCK"
    return {
        "overall": overall,
        "core_red_count": 1 if failing else 0,
        "silk_red_count": 0,
        "advisory_red_count": 0,
        "warn_count": 0,
        "core_red_items": [{"category": "core_gap"}] if failing else [],
        "silk_red_items": [],
        "advisory_red_items": [],
    }


def sync_receipt(ctx, report_data=None):
    receipt = load(ctx["receipt_path"])
    report_path = ctx["report_path"]
    if report_data is not None:
        save(report_path, report_data)
    for key in SCALARS + BASES:
        receipt.pop(key, None)
    receipt["sha256"] = sha(report_path)
    data = load(report_path)
    for key in SCALARS:
        if key in data:
            receipt[key] = data[key]
    for base in BASES:
        if base + "_items" in data:
            receipt[base] = [v["category"] for v in data[base + "_items"]]
    save(ctx["receipt_path"], receipt)
    return receipt


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def build(self, mode="parse", overall="PASS", report=None, rc=None,
              with_report=True, native=None, blocked=None):
        self._seq = getattr(self, "_seq", 0) + 1
        base = self.base / ("case%d" % self._seq)
        inp = base / "inputs"
        inp.mkdir(parents=True)
        src, tool, worker = inp / "source.gbr", inp / "tool.py", inp / "worker.py"
        board_file = inp / "board.json"
        src.write_bytes(b"G04 source*\n")
        tool.write_bytes(b"# tool\n")
        worker.write_bytes(b"# worker\n")
        board_file.write_text('{"board":"B1"}', encoding="utf-8")
        task = base / "task"
        result = task / "result"
        result.mkdir(parents=True)
        category = "cat" if mode == "inspect" else None
        if rc is None:
            rc = 2 if blocked else {"PASS": 0, "BLOCK": 1, "PASS_WITH_WARN": 0}[overall]
            if mode == "inspect":
                rc = 0
        inputs = {"source": src, "tool": tool, "worker": worker}
        if mode == "inspect":
            inputs["board"] = board_file
        job = {
            "board": "B1", "mode": mode, "category": category,
            "files": {k: {"path": str(v), "sha256": sha(v)} for k, v in inputs.items()},
        }
        save(task / "job.json", job)
        (task / "prompt.txt").write_text("prompt\n", encoding="utf-8")
        cmd = [sys.executable, "-B", str(tool), mode]
        if mode == "run":
            cmd += ["--gerber", str(src), "--out-dir", os.path.join("result", "native"),
                    "--strict-silk"]
        else:
            cmd += [str(src)]
        if mode == "inspect":
            cmd += ["--category", category, "--board-json", str(board_file),
                    "--severity", "ALL"]
        report_arg = os.path.join("result", "report.json")
        cmd += ["--json-out", report_arg]
        report_path = result / "report.json"
        if report is None:
            report = default_report(mode, overall)
        receipt = {"board": "B1", "mode": mode, "rc": rc, "source": sha(src),
                   "command": cmd, "log": "result/execution.log"}
        if with_report:
            save(report_path, report)
            receipt["report"] = report_arg
            receipt["sha256"] = sha(report_path)
            for key in SCALARS:
                if key in report:
                    receipt[key] = report[key]
            for base in BASES:
                if base + "_items" in report:
                    receipt[base] = [v["category"] for v in report[base + "_items"]]
        if native is None:
            native = mode == "run" and not blocked
        native_path = result / "native" / "dfm-result" / "dfm.zip"
        if native:
            native_path.parent.mkdir(parents=True)
            with zipfile.ZipFile(native_path, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("result.txt", "native result\n")
            receipt["native"] = sha(native_path)
        if blocked is not None:
            receipt["blocked"] = blocked
            receipt["rc"] = rc
        save(result / "receipt.json", receipt)
        (result / "execution.log").write_text("log\n", encoding="utf-8")
        return {
            "task": task, "job_path": task / "job.json", "src": src,
            "tool": tool, "worker": worker, "board_file": board_file,
            "receipt_path": result / "receipt.json", "report_path": report_path,
            "native_path": native_path, "report": report,
        }

    def assert_invalid(self, task):
        out = result_guard.verify(task)
        self.assertIs(out["valid"], False)
        self.assertEqual(out["status"], "INVALID")
        self.assertTrue(out["errors"], out)
        return out

    def run_cli(self, task):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = result_guard.main([str(task)])
        return code, json.loads(buf.getvalue())

    def test_valid_parse_pass_and_cli(self):
        ctx = self.build("parse", "PASS")
        out = result_guard.verify(ctx["task"])
        self.assertEqual(out, {"valid": True, "status": "PASS", "errors": []})
        code, payload = self.run_cli(ctx["task"])
        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "PASS")
        self.assertTrue(payload["valid"])

    def test_valid_parse_block(self):
        ctx = self.build("parse", "BLOCK")
        out = result_guard.verify(ctx["task"])
        self.assertEqual(out, {"valid": True, "status": "BLOCK", "errors": []})
        code, _ = self.run_cli(ctx["task"])
        self.assertEqual(code, 1)

    def test_valid_run_with_native_zip(self):
        ctx = self.build("run", "PASS")
        out = result_guard.verify(ctx["task"])
        self.assertEqual(out, {"valid": True, "status": "PASS", "errors": []})

    def test_valid_inspect_results(self):
        ctx = self.build("inspect")
        out = result_guard.verify(ctx["task"])
        self.assertEqual(out, {"valid": True, "status": "INSPECTED", "errors": []})

    def test_missing_report_is_not_a_board_failure(self):
        ctx=self.build("parse",with_report=False,blocked="missing",rc=2)
        self.assertFalse(result_guard.verify(ctx["task"])["valid"])
        self.assertEqual(self.run_cli(ctx["task"])[0],2)

    def test_missing_native_is_not_a_board_failure(self):
        ctx=self.build("run",native=False,blocked="missing",rc=2)
        self.assertFalse(result_guard.verify(ctx["task"])["valid"])

    def test_actual_warn(self):
        data=default_report("parse","PASS_WITH_WARN")
        data.update(warn_count=1,warn_items=[{"category":"bridge"}])
        ctx=self.build("parse","PASS_WITH_WARN",report=data)
        self.assertEqual(result_guard.verify(ctx["task"])["status"],"PASS_WITH_WARN")

    def test_invalid_cli_exit_two(self):
        ctx = self.build("parse", "PASS")
        ctx["src"].write_bytes(b"changed\n")
        code, payload = self.run_cli(ctx["task"])
        self.assertEqual(code, 2)
        self.assertEqual(payload["status"], "INVALID")
        self.assertFalse(payload["valid"])
        self.assertTrue(payload["errors"])

    def test_changed_input_hash_rejected(self):
        ctx = self.build("parse", "PASS")
        ctx["worker"].write_bytes(b"# tampered worker\n")
        self.assert_invalid(ctx["task"])

    def test_report_hash_mismatch_rejected(self):
        ctx = self.build("parse", "PASS")
        ctx["report_path"].write_text(Path(ctx["report_path"]).read_text(encoding="utf-8") + " ",
                                      encoding="utf-8")
        self.assert_invalid(ctx["task"])

    def test_forged_pass_with_red_rejected(self):
        ctx = self.build("parse", "PASS")
        data = load(ctx["report_path"])
        data["core_red_count"] = 1
        data["core_red_items"] = [{"category": "core_gap"}]
        sync_receipt(ctx, data)
        self.assert_invalid(ctx["task"])

    def test_pass_with_nonzero_rc_rejected(self):
        ctx = self.build("parse", "PASS")
        receipt = load(ctx["receipt_path"])
        receipt["rc"] = 1
        save(ctx["receipt_path"], receipt)
        self.assert_invalid(ctx["task"])

    def test_invalid_rc_value_rejected(self):
        ctx = self.build("parse", "PASS")
        receipt = load(ctx["receipt_path"])
        receipt["rc"] = 9
        save(ctx["receipt_path"], receipt)
        self.assert_invalid(ctx["task"])

    def test_board_and_mode_mismatch_rejected(self):
        for field, value in (("board", "OTHER"), ("mode", "inspect")):
            with self.subTest(field=field):
                ctx = self.build("parse", "PASS")
                receipt = load(ctx["receipt_path"])
                receipt[field] = value
                save(ctx["receipt_path"], receipt)
                self.assert_invalid(ctx["task"])

    def test_escaping_report_path_rejected(self):
        ctx = self.build("parse", "PASS")
        evil = ctx["task"].parent / "evil.json"
        save(evil, default_report("parse", "PASS"))
        receipt = load(ctx["receipt_path"])
        receipt["report"] = os.path.join("..", "evil.json")
        save(ctx["receipt_path"], receipt)
        self.assert_invalid(ctx["task"])

    def test_escaping_command_paths_and_shell_rejected(self):
        for mutate in ("outdir", "report", "shell"):
            with self.subTest(mutate=mutate):
                ctx = self.build("run", "PASS")
                receipt = load(ctx["receipt_path"])
                cmd = receipt["command"]
                if mutate == "outdir":
                    cmd[7] = os.path.join("..", "native")
                elif mutate == "report":
                    cmd[10] = os.path.join("..", "report.json")
                else:
                    receipt["command"] = ["cmd", "/c", "echo", "x"]
                save(ctx["receipt_path"], receipt)
                self.assert_invalid(ctx["task"])

    def test_corrupt_native_zip_with_matching_hash_rejected(self):
        ctx = self.build("run", "PASS")
        ctx["native_path"].write_bytes(b"not a zip")
        receipt = load(ctx["receipt_path"])
        receipt["native"] = sha(ctx["native_path"])
        save(ctx["receipt_path"], receipt)
        self.assert_invalid(ctx["task"])

    def test_native_zip_hash_mismatch_rejected(self):
        ctx = self.build("run", "PASS")
        with zipfile.ZipFile(ctx["native_path"], "w") as zf:
            zf.writestr("other.txt", "changed\n")
        self.assert_invalid(ctx["task"])

    def test_native_zip_traversal_rejected(self):
        ctx = self.build("run", "PASS")
        with zipfile.ZipFile(ctx["native_path"], "w") as zf:
            zf.writestr("../escape.txt", "x")
        receipt = load(ctx["receipt_path"])
        receipt["native"] = sha(ctx["native_path"])
        save(ctx["receipt_path"], receipt)
        self.assert_invalid(ctx["task"])

    def test_run_missing_native_without_blocked_rejected(self):
        ctx = self.build("run", "PASS", native=False)
        self.assert_invalid(ctx["task"])

    def test_empty_report_rejected(self):
        for raw in (b"", b"   \n", b"{}"):
            with self.subTest(raw=raw):
                ctx = self.build("parse", "PASS")
                ctx["report_path"].write_bytes(raw)
                receipt = load(ctx["receipt_path"])
                receipt["sha256"] = sha(ctx["report_path"])
                save(ctx["receipt_path"], receipt)
                self.assert_invalid(ctx["task"])

    def test_inspect_requires_nonempty_results_dict(self):
        for report in ({"overall": "PASS"}, {"results": []}, {"results": {}}):
            with self.subTest(report=report):
                ctx = self.build("inspect", report=report)
                out = self.assert_invalid(ctx["task"])
                self.assertTrue(any("results" in e for e in out["errors"]))

    def test_summary_field_mismatch_rejected(self):
        ctx = self.build("parse", "BLOCK")
        receipt = load(ctx["receipt_path"])
        receipt["core_red_count"] = 0
        save(ctx["receipt_path"], receipt)
        self.assert_invalid(ctx["task"])

    def test_summary_items_mismatch_rejected(self):
        ctx = self.build("parse", "BLOCK")
        receipt = load(ctx["receipt_path"])
        receipt["core_red"] = []
        save(ctx["receipt_path"], receipt)
        self.assert_invalid(ctx["task"])

    def test_duplicate_json_key_rejected(self):
        ctx = self.build("parse", "PASS")
        raw = ('{"overall":"PASS","overall":"PASS","core_red_count":0,'
               '"core_red_items":[]}').encode("utf-8")
        ctx["report_path"].write_bytes(raw)
        receipt = load(ctx["receipt_path"])
        receipt["sha256"] = sha(ctx["report_path"])
        save(ctx["receipt_path"], receipt)
        self.assert_invalid(ctx["task"])

    def test_unknown_receipt_field_rejected(self):
        ctx = self.build("parse", "PASS")
        receipt = load(ctx["receipt_path"])
        receipt["override"] = True
        save(ctx["receipt_path"], receipt)
        self.assert_invalid(ctx["task"])

    def test_missing_receipt_rejected(self):
        ctx = self.build("parse", "PASS")
        ctx["receipt_path"].unlink()
        self.assert_invalid(ctx["task"])


if __name__ == "__main__":
    unittest.main()
