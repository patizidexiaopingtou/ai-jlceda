#!/usr/bin/env python3
"""Tests for the built-in experience matcher and its CLI."""

import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))

import json
import os
import subprocess
import sys
import unittest

import experience_match as em


SCRIPT = os.path.join(os.path.abspath(os.path.join(os.path.dirname(__file__), "../../scripts")), "experience_match.py")
PUBLIC_KEYS = ["id", "title", "action", "evidence"]

QUERIES = {
    "dfm_fromhandle_timeout": (
        "DFM FromHandle COM 0x80131505 超时",
        "DFM FromHandle COM 0x80131505 timeout",
    ),
    "pth_ar_nonplated_mounting_hole": (
        "pth_ar 非金属化安装孔怎么核验",
        "pth_ar non-plated mounting hole verification",
    ),
    "solder_mask_opening_reopen_rollback": (
        "阻焊开窗重开回退不一致",
        "solder mask opening reopen fallback",
    ),
    "delete_residual_trace": (
        "删除残线前怎么确认",
        "delete residual trace verification",
    ),
    "pcbnetlist_multi_board_order": (
        "pcbNetlist 多板顺序不对",
        "pcbNetlist multi-board order mismatch",
    ),
    "gerber_aperture_numbering": (
        "Gerber 光圈编号冲突",
        "Gerber aperture numbering conflict",
    ),
    "dfm_secondary_model_duplicate_retrieval": (
        "DFM 副模型重复检索",
        "DFM secondary model duplicate retrieval",
    ),
}

ALL_QUERY = (
    "fromhandle pth_ar 开窗重开 残线 pcbnetlist 光圈编号 副模型重复检索"
)


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-B", SCRIPT, *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=30,
    )


class MatchTests(unittest.TestCase):
    def assert_shape(self, results):
        self.assertIsInstance(results, list)
        for item in results:
            self.assertIsInstance(item, dict)
            self.assertEqual(list(item.keys()), PUBLIC_KEYS)
            for key in PUBLIC_KEYS:
                self.assertIsInstance(item[key], str)
                self.assertTrue(item[key].strip())

    def test_chinese_and_english_queries_rank_expected_first(self):
        for expected_id, (zh, en) in QUERIES.items():
            for language, text in (("zh", zh), ("en", en)):
                with self.subTest(exp_id=expected_id, language=language):
                    results = em.match(text, limit=10)
                    self.assert_shape(results)
                    self.assertTrue(results)
                    self.assertEqual(results[0]["id"], expected_id)

    def test_catalog_covers_exactly_the_seven_experiences(self):
        results = em.match(ALL_QUERY, limit=20)
        self.assert_shape(results)
        self.assertEqual({item["id"] for item in results}, set(QUERIES))
        self.assertEqual(len(results), 7)

    def test_variants_and_synonyms(self):
        cases = {
            "from_handle timed out": "dfm_fromhandle_timeout",
            "异常码 80131505": "dfm_fromhandle_timeout",
            "NPTH mounting hole": "pth_ar_nonplated_mounting_hole",
            "安装孔 非金属化": "pth_ar_nonplated_mounting_hole",
            "solder mask window rollback": "solder_mask_opening_reopen_rollback",
            "开窗 回退": "solder_mask_opening_reopen_rollback",
            "stray traces": "delete_residual_trace",
            "residual copper": "delete_residual_trace",
            "pcb netlist multi board order": "pcbnetlist_multi_board_order",
            "多板网表 顺序": "pcbnetlist_multi_board_order",
            "aperture id conflict": "gerber_aperture_numbering",
            "D code numbering": "gerber_aperture_numbering",
            "DFM secondary model": "dfm_secondary_model_duplicate_retrieval",
            "dfm 副模型 重复查询": "dfm_secondary_model_duplicate_retrieval",
        }
        for text, expected_id in cases.items():
            with self.subTest(text=text):
                results = em.match(text, limit=1)
                self.assertEqual([item["id"] for item in results], [expected_id])

    def test_empty_and_irrelevant_text_returns_empty(self):
        texts = [
            "",
            "   \n\t",
            "今天天气不错",
            "hello world",
            "DFM",
            "Gerber",
            "timeout",
            "COM",
            "PCB",
            "DFM 超时",
            "COM timeout",
            "安装孔",
            "pth",
            "npth",
            "开窗",
            "回退",
            "solder mask opening",
            "solder mask",
            "网表",
            "多板",
            "aperture",
            "D codes",
            "duplicate retrieval",
            "副模型",
        ]
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(em.match(text), [])

    def test_default_and_custom_limits(self):
        results = em.match(ALL_QUERY, limit=20)
        self.assertEqual(
            [item["id"] for item in results],
            [
                "solder_mask_opening_reopen_rollback",
                "dfm_secondary_model_duplicate_retrieval",
                "gerber_aperture_numbering",
                "pth_ar_nonplated_mounting_hole",
                "dfm_fromhandle_timeout",
                "pcbnetlist_multi_board_order",
                "delete_residual_trace",
            ],
        )
        self.assertEqual(em.match(ALL_QUERY), results[:3])
        self.assertEqual(em.match(ALL_QUERY, limit=1), results[:1])
        self.assertEqual(em.match(ALL_QUERY, limit=0), [])
        self.assertEqual(em.match(ALL_QUERY, limit=100), results)

    def test_stable_tie_order_is_independent_of_query_word_order(self):
        forward = em.match("pcbnetlist fromhandle")
        reverse = em.match("fromhandle pcbnetlist")
        expected = ["dfm_fromhandle_timeout", "pcbnetlist_multi_board_order"]
        self.assertEqual([item["id"] for item in forward], expected)
        self.assertEqual([item["id"] for item in reverse], expected)
        self.assertEqual(forward, em.match("pcbnetlist fromhandle"))
        self.assertEqual(forward, reverse)

    def test_results_are_copies(self):
        first = em.match("fromhandle")
        first[0]["title"] = "changed"
        second = em.match("fromhandle")
        self.assertNotEqual(first[0]["title"], second[0]["title"])

    def test_validation_errors(self):
        for bad_text in (None, 123, b"fromhandle", ["fromhandle"]):
            with self.subTest(text=bad_text):
                with self.assertRaises(TypeError):
                    em.match(bad_text)
        for bad_limit in (True, False, 1.0, "3", None):
            with self.subTest(limit=bad_limit):
                with self.assertRaises(TypeError):
                    em.match("fromhandle", limit=bad_limit)
        with self.assertRaises(ValueError):
            em.match("fromhandle", limit=-1)
        with self.assertRaises(TypeError):
            em.match("fromhandle", 1)

    def test_advice_is_verification_only(self):
        forbidden = (
            "自动",
            "豁免",
            "免检",
            "杀进程",
            "结束进程",
            "taskkill",
            "kill",
            "接管",
            "waive",
            "exempt",
            "take over",
            "takeover",
        )
        for expected_id, (zh, _) in QUERIES.items():
            result = em.match(zh, limit=1)[0]
            self.assertEqual(result["id"], expected_id)
            self.assertTrue(result["action"].startswith("建议"))
            combined = (result["action"] + " " + result["evidence"]).lower()
            for term in forbidden:
                self.assertNotIn(term, combined, msg=(expected_id, term))


class CliTests(unittest.TestCase):
    def test_cli_outputs_utf8_json_with_limit(self):
        proc = run_cli(ALL_QUERY, "--limit", "2")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(proc.stdout.endswith(b"\n"))
        self.assertNotIn(b"\r", proc.stdout)
        payload = json.loads(proc.stdout.decode("utf-8"))
        self.assertEqual(
            [item["id"] for item in payload],
            [
                "solder_mask_opening_reopen_rollback",
                "dfm_secondary_model_duplicate_retrieval",
            ],
        )
        for item in payload:
            self.assertEqual(list(item.keys()), PUBLIC_KEYS)

    def test_cli_empty_text_and_zero_limit(self):
        for args in (("",), ("", "--limit", "0"), ("今天天气不错",)):
            with self.subTest(args=args):
                proc = run_cli(*args)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(json.loads(proc.stdout.decode("utf-8")), [])
                self.assertEqual(proc.stderr, b"")

    def test_cli_errors_are_nonzero_and_clear_json(self):
        cases = (
            (("fromhandle", "--limit", "-1"), "non-negative"),
            (("fromhandle", "--limit", "bad"), "invalid int"),
            ((), "required"),
        )
        for args, expected in cases:
            with self.subTest(args=args):
                proc = run_cli(*args)
                self.assertNotEqual(proc.returncode, 0)
                self.assertEqual(proc.stdout, b"")
                error = json.loads(proc.stderr.decode("utf-8"))
                self.assertIsInstance(error.get("error"), str)
                self.assertIn(expected, error["error"])


if __name__ == "__main__":
    unittest.main()
