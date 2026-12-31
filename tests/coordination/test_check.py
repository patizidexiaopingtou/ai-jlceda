#!/usr/bin/env python3
"""incremental_check 的单元测试，覆盖复用边界、全检回退与 CLI 异常。"""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import incremental_check as inc

CHECKS = [
    "erc", "sync", "drc", "copper", "mask",
    "silk", "dfm", "bom", "cpl",
]
CATEGORIES = [
    "schematic", "bom", "placement", "routing", "copper",
    "mask", "silk", "outline", "drill",
]
BASE = {
    "tool": "ai-jlceda-0.65",
    "rules": "rules:default",
    "schematic": "sch:1",
    "bom": "bom:1",
    "placement": "plc:1",
    "routing": "rt:1",
    "copper": "cu:1",
    "mask": "msk:1",
    "silk": "slk:1",
    "outline": "out:1",
    "drill": "drl:1",
}
EXPECTED = {
    "schematic": {"erc", "sync", "bom"},
    "bom": {"sync", "bom", "cpl", "dfm"},
    "placement": {"sync", "drc", "copper", "mask", "silk", "dfm", "cpl"},
    "routing": {"sync", "drc", "copper", "mask", "dfm"},
    "copper": {"drc", "copper", "mask", "dfm"},
    "mask": {"drc", "mask", "silk", "dfm"},
    "silk": {"drc", "silk", "dfm"},
    "outline": {"drc", "copper", "mask", "silk", "dfm", "cpl"},
    "drill": {"drc", "copper", "mask", "dfm"},
}
SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "incremental_check.py"


def make_previous(**overrides):
    data = dict(BASE)
    data["passed"] = list(CHECKS)
    data.update(overrides)
    return data


def make_current(**overrides):
    data = dict(BASE)
    data.update(overrides)
    return data


def ordered(names):
    wanted = set(names)
    return [name for name in CHECKS if name in wanted]


class PlanTests(unittest.TestCase):
    def assertFull(self, result):
        self.assertEqual(result["checks"], CHECKS)
        self.assertEqual(result["reused"], [])
        self.assertRegex(result["reason"], r"[\u4e00-\u9fff]")

    def test_unchanged_with_all_passed_reuses_everything(self):
        result = inc.plan(make_previous(), make_current())
        self.assertEqual(result["checks"], [])
        self.assertEqual(result["reused"], CHECKS)
        self.assertRegex(result["reason"], r"[\u4e00-\u9fff]")

    def test_only_explicitly_passed_checks_are_reused(self):
        result = inc.plan(
            make_previous(passed=["erc", "silk", "drc"]),
            make_current(),
        )
        self.assertEqual(result["reused"], ["erc", "drc", "silk"])
        self.assertEqual(
            result["checks"],
            ["sync", "copper", "mask", "dfm", "bom", "cpl"],
        )

    def test_empty_or_unknown_passed_entries_are_never_reused(self):
        result = inc.plan(
            make_previous(passed=["erc", "erc", "future", None, "DRC"]),
            make_current(),
        )
        self.assertEqual(result["reused"], ["erc"])
        self.assertEqual(
            result["checks"],
            ["sync", "drc", "copper", "mask", "silk", "dfm", "bom", "cpl"],
        )
        self.assertFull(inc.plan(make_previous(passed=[]), make_current()))

    def test_silk_only_reruns_exactly_silk_dfm_drc(self):
        result = inc.plan(make_previous(), make_current(silk="slk:2"))
        self.assertEqual(result["checks"], ["drc", "silk", "dfm"])
        self.assertEqual(
            result["reused"],
            ["erc", "sync", "copper", "mask", "bom", "cpl"],
        )
        self.assertIn("silk", result["reason"])
        self.assertRegex(result["reason"], r"[\u4e00-\u9fff]")

    def test_silk_only_still_does_not_reuse_affected_passed_silk(self):
        result = inc.plan(
            make_previous(passed=["erc", "silk", "bom", "copper"]),
            make_current(silk="slk:2"),
        )
        self.assertEqual(result["reused"], ["erc", "copper", "bom"])
        self.assertEqual(
            result["checks"],
            ["sync", "drc", "mask", "silk", "dfm", "cpl"],
        )

    def test_routing_change_reruns_at_least_core_checks(self):
        result = inc.plan(make_previous(), make_current(routing="rt:2"))
        required = {"sync", "drc", "copper", "mask", "dfm"}
        self.assertTrue(required.issubset(result["checks"]))
        self.assertEqual(result["checks"], ordered(required))
        self.assertEqual(result["reused"], ["erc", "silk", "bom", "cpl"])

    def test_single_category_dependency_mapping(self):
        for field in CATEGORIES:
            with self.subTest(field=field):
                current = make_current(**{field: "changed-" + field})
                result = inc.plan(make_previous(), current)
                self.assertEqual(result["checks"], ordered(EXPECTED[field]))
                self.assertEqual(
                    result["reused"],
                    ordered(set(CHECKS) - EXPECTED[field]),
                )
                self.assertIn(field, result["reason"])
                self.assertRegex(result["reason"], r"[\u4e00-\u9fff]")

    def test_multiple_changes_take_union_of_affected_checks(self):
        result = inc.plan(
            make_previous(),
            make_current(silk="slk:2", copper="cu:2"),
        )
        affected = EXPECTED["silk"] | EXPECTED["copper"]
        self.assertEqual(result["checks"], ordered(affected))
        self.assertEqual(
            result["reused"], ordered(set(CHECKS) - affected)
        )

    def test_final_true_forces_full_check_even_without_changes(self):
        result = inc.plan(make_previous(), make_current(), final=True)
        self.assertFull(result)
        self.assertIn("final=True", result["reason"])

        minimal = inc.plan({"only": 1}, {"other": 2}, final=True)
        self.assertFull(minimal)

    def test_tool_or_rules_change_forces_full_check(self):
        cases = [
            {"tool": "ai-jlceda-0.66"},
            {"rules": "rules:strict"},
            {"tool": "ai-jlceda-0.66", "rules": "rules:strict"},
        ]
        for overrides in cases:
            with self.subTest(overrides=overrides):
                result = inc.plan(make_previous(), make_current(**overrides))
                self.assertFull(result)
                self.assertIn("全量检查", result["reason"])

    def test_unknown_change_forces_full_check(self):
        cases = [
            (make_previous(), make_current(mystery="new")),
            (make_previous(mystery="a"), make_current(mystery="b")),
            (make_previous(mystery="a"), make_current()),
            (make_previous(), make_current(meta={"extra": True})),
        ]
        for previous, current in cases:
            with self.subTest(previous=previous, current=current):
                result = inc.plan(previous, current)
                self.assertFull(result)
                self.assertIn("未知变化", result["reason"])

    def test_identical_extra_fields_do_not_invalidate_incremental_plan(self):
        result = inc.plan(
            make_previous(note="same"),
            make_current(note="same"),
        )
        self.assertEqual(result["checks"], [])
        self.assertEqual(result["reused"], CHECKS)

    def test_missing_fields_force_full_check(self):
        for field in ("tool", "rules") + tuple(CATEGORIES):
            for side in ("previous", "current"):
                with self.subTest(field=field, side=side):
                    previous = make_previous()
                    current = make_current()
                    target = previous if side == "previous" else current
                    del target[field]
                    result = inc.plan(previous, current)
                    self.assertFull(result)
                    self.assertIn(field, result["reason"])

        previous = make_previous()
        del previous["passed"]
        result = inc.plan(previous, make_current())
        self.assertFull(result)
        self.assertIn("passed", result["reason"])

    def test_invalid_field_values_force_full_check(self):
        bad_values = ("", "   ", None, 65, ["x"])
        for field in ("tool", "rules") + tuple(CATEGORIES):
            for bad in bad_values:
                for side in ("previous", "current"):
                    with self.subTest(field=field, bad=bad, side=side):
                        previous = make_previous()
                        current = make_current()
                        target = previous if side == "previous" else current
                        target[field] = bad
                        result = inc.plan(previous, current)
                        self.assertFull(result)
                        self.assertIn(field, result["reason"])

    def test_invalid_passed_container_forces_full_check(self):
        for bad in ("drc", None, {"drc": True}, ("drc",)):
            with self.subTest(bad=bad):
                result = inc.plan(
                    make_previous(passed=bad),
                    make_current(),
                )
                self.assertFull(result)
                self.assertIn("passed", result["reason"])

    def test_non_dict_inputs_raise_type_error(self):
        for previous, current in (
            (None, make_current()),
            (make_previous(), []),
            ("previous", "current"),
        ):
            with self.subTest(previous=previous, current=current):
                with self.assertRaises(TypeError):
                    inc.plan(previous, current)
                with self.assertRaises(TypeError):
                    inc.plan(previous, current, final=True)


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="incremental_check_")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def write_json(self, name, value):
        path = self.tmp / name
        if isinstance(value, str):
            text = value
        else:
            text = json.dumps(value, ensure_ascii=False)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        return str(path)

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT)] + list(args),
            cwd=str(self.tmp),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
        )

    def test_cli_outputs_utf8_json_with_lf(self):
        previous = self.write_json("prev.json", make_previous())
        current = self.write_json("cur.json", make_current(silk="slk:2"))
        proc = self.run_cli(previous, current)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, b"")
        self.assertNotIn(b"\r", proc.stdout)
        text = proc.stdout.decode("utf-8")
        self.assertIn("变化字段", text)
        result = json.loads(text)
        self.assertEqual(result["checks"], ["drc", "silk", "dfm"])
        self.assertEqual(
            result["reused"],
            ["erc", "sync", "copper", "mask", "bom", "cpl"],
        )
        self.assertRegex(result["reason"], r"[\u4e00-\u9fff]")

    def test_cli_final_flag_runs_all_checks(self):
        previous = self.write_json("prev.json", make_previous())
        current = self.write_json("cur.json", make_current())
        proc = self.run_cli(previous, current, "--final")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn(b"\r", proc.stdout)
        result = json.loads(proc.stdout.decode("utf-8"))
        self.assertEqual(result["checks"], CHECKS)
        self.assertEqual(result["reused"], [])
        self.assertIn("final=True", result["reason"])

    def test_cli_invalid_json_fails_cleanly(self):
        previous = self.write_json("bad.json", "{not-json")
        current = self.write_json("cur.json", make_current())
        proc = self.run_cli(previous, current)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, b"")
        error = proc.stderr.decode("utf-8")
        self.assertIn("JSON", error)
        self.assertNotIn("Traceback", error)

    def test_cli_missing_file_fails_cleanly(self):
        previous = str(self.tmp / "missing.json")
        current = self.write_json("cur.json", make_current())
        proc = self.run_cli(previous, current)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, b"")
        error = proc.stderr.decode("utf-8")
        self.assertIn("无法读取", error)
        self.assertNotIn("Traceback", error)

    def test_cli_non_object_json_fails_cleanly(self):
        previous = self.write_json("prev.json", make_previous())
        current = self.write_json("array.json", "[]")
        proc = self.run_cli(previous, current)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, b"")
        error = proc.stderr.decode("utf-8")
        self.assertIn("JSON 对象", error)
        self.assertNotIn("Traceback", error)


if __name__ == "__main__":
    unittest.main()
