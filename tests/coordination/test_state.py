#!/usr/bin/env python3
"""project_state 测试：默认状态、浅合并、乐观锁、损坏拒绝、原子写、跨进程锁与 CLI。"""

import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import project_state as ps

ROOT_DIR = Path(__file__).resolve().parents[2] / "scripts"
SCRIPT = str(ROOT_DIR / "project_state.py")
DEFAULT_STATE = {
    "revision": 0,
    "constraints": {},
    "issues": [],
    "decisions": [],
    "verification": {},
}


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-B", SCRIPT] + list(args),
        cwd=str(ROOT_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


class StateTestCase(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.state_dir = self.root / ".ai-jlceda"
        self.path = self.state_dir / "project.json"

    def write_raw(self, payload):
        self.state_dir.mkdir(exist_ok=True)
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        self.path.write_bytes(payload)

    def seed(self, state):
        self.write_raw(json.dumps(state, ensure_ascii=False))

    def temp_files(self):
        if not self.state_dir.exists():
            return []
        return [p for p in self.state_dir.iterdir() if p.name.endswith(".tmp")]


class LoadStateTests(StateTestCase):
    def test_missing_returns_fresh_default_without_side_effects(self):
        first = ps.load_state(self.root)
        second = ps.load_state(self.root)
        self.assertEqual(first, DEFAULT_STATE)
        self.assertIsNot(first, second)
        first["issues"].append("local-only")
        self.assertEqual(second, DEFAULT_STATE)
        self.assertFalse(self.state_dir.exists())

    def test_existing_state_is_normalized_and_unknown_fields_kept(self):
        self.seed({"revision": 4, "custom": {"owner": "硬件组"}})
        state = ps.load_state(self.root)
        self.assertEqual(state["revision"], 4)
        self.assertEqual(state["constraints"], {})
        self.assertEqual(state["issues"], [])
        self.assertEqual(state["decisions"], [])
        self.assertEqual(state["verification"], {})
        self.assertEqual(state["custom"], {"owner": "硬件组"})


class UpdateStateTests(StateTestCase):
    def test_missing_state_is_created_at_revision_one(self):
        result = ps.update_state(self.root, {"issues": [{"id": "I-1"}]}, 0)
        self.assertEqual(result["revision"], 1)
        self.assertEqual(result["issues"], [{"id": "I-1"}])
        self.assertEqual(result["constraints"], {})
        self.assertEqual(result["decisions"], [])
        self.assertEqual(result["verification"], {})
        self.assertEqual(ps.load_state(self.root), result)

    def test_shallow_merge_preserves_unpatched_and_unknown_fields(self):
        initial = {
            "revision": 2,
            "constraints": {"board": "A", "nested": {"keep": True}},
            "issues": [{"id": "I-1"}],
            "decisions": ["D-1"],
            "verification": {"erc": "pass"},
            "custom": {"keep": [1, 2]},
        }
        self.seed(initial)
        result = ps.update_state(
            self.root, {"constraints": {"board": "B"}, "extra": "新增"}, 2
        )
        self.assertEqual(result["revision"], 3)
        self.assertEqual(result["constraints"], {"board": "B"})
        self.assertEqual(result["issues"], initial["issues"])
        self.assertEqual(result["decisions"], initial["decisions"])
        self.assertEqual(result["verification"], initial["verification"])
        self.assertEqual(result["custom"], initial["custom"])
        self.assertEqual(result["extra"], "新增")
        self.assertEqual(ps.load_state(self.root), result)
        saved = json.loads(self.path.read_bytes().decode("utf-8"))
        self.assertEqual(saved, result)

    def test_persisted_file_is_utf8_with_lf(self):
        result = ps.update_state(self.root, {"decisions": ["采用方案甲"]}, 0)
        raw = self.path.read_bytes()
        self.assertIn("采用方案甲".encode("utf-8"), raw)
        self.assertNotIn(b"\r\n", raw)
        self.assertTrue(raw.endswith(b"\n"))
        self.assertEqual(json.loads(raw.decode("utf-8")), result)

    def test_patch_revision_is_forbidden_even_when_equal(self):
        cases = (
            {"revision": 1},
            {"revision": 0},
            {"revision": None},
            {"constraints": {"x": 1}, "revision": 9},
        )
        for patch in cases:
            with self.subTest(patch=patch):
                with self.assertRaises(ps.PatchError):
                    ps.update_state(self.root, patch, 0)
        self.assertFalse(self.state_dir.exists())

        self.seed({"revision": 0, "constraints": {}, "issues": [], "decisions": [], "verification": {}})
        before = self.path.read_bytes()
        with self.assertRaises(ps.PatchError):
            ps.update_state(self.root, {"revision": 1}, 0)
        self.assertEqual(self.path.read_bytes(), before)

    def test_revision_conflict_rejects_without_writing(self):
        initial = {"revision": 1, "constraints": {}, "issues": ["old"], "decisions": [], "verification": {}}
        self.seed(initial)
        before = self.path.read_bytes()
        with self.assertRaises(ps.RevisionConflictError) as caught:
            ps.update_state(self.root, {"issues": ["new"]}, 0)
        message = str(caught.exception)
        self.assertIn("revision", message)
        self.assertIn("expected 0", message)
        self.assertIn("actual 1", message)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(ps.load_state(self.root), initial)
        self.assertEqual(self.temp_files(), [])

    def test_invalid_expected_revision_is_rejected(self):
        self.seed({"revision": 1, "constraints": {}, "issues": [], "decisions": [], "verification": {}})
        before = self.path.read_bytes()
        for expected in (-1, True, "1", 1.0, None):
            with self.subTest(expected=expected):
                with self.assertRaises(ps.StateError):
                    ps.update_state(self.root, {"issues": ["x"]}, expected)
        self.assertEqual(self.path.read_bytes(), before)

    def test_invalid_patches_are_rejected_before_creating_state(self):
        bad_patches = (
            [],
            "text",
            None,
            3,
            {"constraints": []},
            {"issues": {}},
            {"decisions": None},
            {"verification": []},
            {"issues": [float("nan")]},
            {"issues": ["\ud800"]},
            {"constraints": {1: "non-string-key"}},
        )
        for patch in bad_patches:
            with self.subTest(patch=patch):
                with self.assertRaises(ps.PatchError):
                    ps.update_state(self.root, patch, 0)
        self.assertFalse(self.state_dir.exists())

    def test_empty_patch_bumps_revision_and_keeps_all_fields(self):
        initial = {
            "revision": 5,
            "constraints": {"board": "A"},
            "issues": ["I"],
            "decisions": ["D"],
            "verification": {"drc": "pass"},
            "custom": 7,
        }
        self.seed(initial)
        result = ps.update_state(self.root, {}, 5)
        expected = dict(initial)
        expected["revision"] = 6
        self.assertEqual(result, expected)
        self.assertEqual(ps.load_state(self.root), expected)


class CorruptionAndAtomicityTests(StateTestCase):
    def test_corrupt_state_is_rejected_by_load_and_update(self):
        full_prefix = '"constraints": {}, "issues": [], "decisions": [], "verification": {}'
        payloads = (
            b"",
            b"{broken",
            b"[]",
            b'"text"',
            b'{"constraints": {}}',
            ('{"revision": true, ' + full_prefix + "}").encode("utf-8"),
            ('{"revision": -1, ' + full_prefix + "}").encode("utf-8"),
            ('{"revision": 1.0, ' + full_prefix + "}").encode("utf-8"),
            b'{"revision": 0, "constraints": [], "issues": [], "decisions": [], "verification": {}}',
            b'{"revision": 0, "constraints": {}, "issues": {}, "decisions": [], "verification": {}}',
            b'{"revision": 0, "constraints": {}, "issues": [], "decisions": [], "verification": {"x": NaN}}',
            b"\xff\xfe\x00",
        )
        for payload in payloads:
            with self.subTest(payload=payload[:60]):
                self.write_raw(payload)
                before = self.path.read_bytes()
                with self.assertRaises(ps.StateCorruptedError):
                    ps.load_state(self.root)
                with self.assertRaises(ps.StateCorruptedError):
                    ps.update_state(self.root, {"issues": ["new"]}, 0)
                self.assertEqual(self.path.read_bytes(), before)
                self.assertEqual(self.temp_files(), [])

    def test_replace_failure_keeps_old_state_and_cleans_temp_file(self):
        initial = {"revision": 0, "constraints": {}, "issues": ["old"], "decisions": [], "verification": {}}
        self.seed(initial)
        before = self.path.read_bytes()
        with mock.patch("project_state.os.replace", side_effect=OSError("模拟替换失败")):
            with self.assertRaises(OSError) as caught:
                ps.update_state(self.root, {"issues": ["new"]}, 0)
        self.assertIn("模拟替换失败", str(caught.exception))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(ps.load_state(self.root), initial)
        self.assertEqual(self.temp_files(), [])

    @unittest.skipUnless(os.name == "nt", "仅 Windows 存在共享冲突重试")
    def test_transient_windows_sharing_violation_is_retried(self):
        initial = {"revision": 0, "constraints": {}, "issues": [], "decisions": [], "verification": {}}
        self.seed(initial)
        real_replace = os.replace
        calls = []

        def flaky_replace(source, target):
            calls.append(source)
            if len(calls) == 1:
                raise PermissionError(13, "sharing violation", None, 5)
            return real_replace(source, target)

        with mock.patch("project_state.os.replace", side_effect=flaky_replace):
            result = ps.update_state(self.root, {"issues": ["after-retry"]}, 0)
        self.assertEqual(len(calls), 2)
        self.assertEqual(result["revision"], 1)
        self.assertEqual(ps.load_state(self.root), result)
        self.assertEqual(self.temp_files(), [])

    @unittest.skipUnless(os.name == "nt", "仅 Windows 存在共享冲突重试")
    def test_transient_windows_read_conflict_is_retried(self):
        initial = {"revision": 3, "constraints": {}, "issues": ["keep"], "decisions": [], "verification": {}}
        self.seed(initial)
        real_read = Path.read_bytes
        calls = []

        def flaky_read(path):
            calls.append(path)
            if len(calls) == 1:
                raise PermissionError(13, "sharing violation")
            return real_read(path)

        with mock.patch.object(Path, "read_bytes", flaky_read):
            state = ps.load_state(self.root)
        self.assertEqual(len(calls), 2)
        self.assertEqual(state, initial)


class CrossProcessLockTests(StateTestCase):
    HOLDER = (
        "import sys, time\n"
        "from pathlib import Path\n"
        "import project_state\n"
        "state_dir, ready, release = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])\n"
        "with project_state._exclusive_lock(state_dir):\n"
        "    ready.write_text('locked', encoding='utf-8')\n"
        "    deadline = time.monotonic() + 10\n"
        "    while not release.exists() and time.monotonic() < deadline:\n"
        "        time.sleep(0.01)\n"
    )

    def test_update_waits_for_exclusive_lock_held_by_another_process(self):
        self.state_dir.mkdir()
        ready = self.root / "holder.ready"
        release = self.root / "holder.release"
        proc = subprocess.Popen(
            [sys.executable, "-B", "-c", self.HOLDER, str(self.state_dir), str(ready), str(release)],
            cwd=str(ROOT_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        worker = None
        outcome = {}
        out, err = b"", b""
        try:
            deadline = time.monotonic() + 10
            while not ready.exists():
                if proc.poll() is not None:
                    _, err_text = proc.communicate()
                    self.fail("锁持有进程提前退出: {}".format(err_text.decode("utf-8", "replace")))
                if time.monotonic() >= deadline:
                    self.fail("等待锁持有进程超时")
                time.sleep(0.01)

            def run_update():
                try:
                    outcome["state"] = ps.update_state(self.root, {"issues": ["concurrent"]}, 0)
                except BaseException as exc:
                    outcome["error"] = exc

            worker = threading.Thread(target=run_update)
            worker.start()
            time.sleep(0.3)
            self.assertTrue(worker.is_alive(), "update 未等待其他进程持有的锁")
            self.assertFalse(self.path.exists(), "持锁期间不应写入状态文件")
            release.write_text("go", encoding="utf-8")
            worker.join(10)
            self.assertFalse(worker.is_alive(), "释放锁后 update 未完成")
        finally:
            if not release.exists():
                release.write_text("go", encoding="utf-8")
            try:
                out, err = proc.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                out, err = proc.communicate()
            if worker is not None and worker.is_alive():
                worker.join(5)

        self.assertEqual(proc.returncode, 0, err.decode("utf-8", "replace"))
        self.assertNotIn("error", outcome, outcome.get("error"))
        self.assertEqual(outcome["state"]["revision"], 1)
        self.assertEqual(outcome["state"]["issues"], ["concurrent"])
        self.assertEqual(ps.load_state(self.root)["issues"], ["concurrent"])


class CliTests(StateTestCase):
    def test_show_missing_outputs_default_json_without_creating_files(self):
        completed = run_cli("show", str(self.root))
        self.assertEqual(completed.returncode, 0, completed.stderr.decode("utf-8", "replace"))
        self.assertEqual(json.loads(completed.stdout.decode("utf-8")), DEFAULT_STATE)
        self.assertFalse(self.state_dir.exists())

    def test_update_outputs_json_and_persists_patch(self):
        patch_file = self.root / "patch.json"
        patch_data = {"decisions": ["采用中文方案"], "verification": {"drc": "通过"}}
        patch_file.write_bytes(json.dumps(patch_data, ensure_ascii=False).encode("utf-8"))
        completed = run_cli(
            "update", str(self.root), "--patch", str(patch_file), "--expected", "0"
        )
        self.assertEqual(completed.returncode, 0, completed.stderr.decode("utf-8", "replace"))
        output = json.loads(completed.stdout.decode("utf-8"))
        expected = {
            "revision": 1,
            "constraints": {},
            "issues": [],
            "decisions": ["采用中文方案"],
            "verification": {"drc": "通过"},
        }
        self.assertEqual(output, expected)
        self.assertEqual(ps.load_state(self.root), expected)
        self.assertEqual(json.loads(self.path.read_bytes().decode("utf-8")), expected)

    def test_cli_conflict_reports_json_error_and_keeps_file(self):
        initial = {"revision": 2, "constraints": {}, "issues": [], "decisions": [], "verification": {}}
        self.seed(initial)
        before = self.path.read_bytes()
        patch_file = self.root / "patch.json"
        patch_file.write_text('{"issues": ["new"]}', encoding="utf-8")
        completed = run_cli(
            "update", str(self.root), "--patch", str(patch_file), "--expected", "1"
        )
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(completed.stdout, b"")
        error = json.loads(completed.stderr.decode("utf-8"))["error"]
        self.assertIn("revision", error)
        self.assertIn("expected 1", error)
        self.assertIn("actual 2", error)
        self.assertEqual(self.path.read_bytes(), before)

    def test_cli_rejects_bad_patch_negative_expected_and_corrupt_state(self):
        patch_file = self.root / "patch.json"
        patch_file.write_text('{"issues": ["new"]}', encoding="utf-8")

        bad_json = self.root / "bad.json"
        bad_json.write_bytes(b"{not json")
        completed = run_cli("update", str(self.root), "--patch", str(bad_json), "--expected", "0")
        self.assertNotEqual(completed.returncode, 0)
        error = json.loads(completed.stderr.decode("utf-8"))["error"]
        self.assertIn("JSON", error)
        self.assertFalse(self.state_dir.exists())

        completed = run_cli(
            "update", str(self.root), "--patch", str(self.root / "missing.json"), "--expected", "0"
        )
        self.assertNotEqual(completed.returncode, 0)
        error = json.loads(completed.stderr.decode("utf-8"))["error"]
        self.assertIn("patch", error)
        self.assertFalse(self.state_dir.exists())

        completed = run_cli(
            "update", str(self.root), "--patch", str(patch_file), "--expected", "-1"
        )
        self.assertNotEqual(completed.returncode, 0)
        error = json.loads(completed.stderr.decode("utf-8"))["error"]
        self.assertIn("expected_revision", error)
        self.assertFalse(self.state_dir.exists())

        patch_with_revision = self.root / "revision.json"
        patch_with_revision.write_text('{"revision": 99}', encoding="utf-8")
        completed = run_cli(
            "update", str(self.root), "--patch", str(patch_with_revision), "--expected", "0"
        )
        self.assertNotEqual(completed.returncode, 0)
        error = json.loads(completed.stderr.decode("utf-8"))["error"]
        self.assertIn("revision", error)
        self.assertFalse(self.state_dir.exists())

        corrupt = b'{"revision": 0, "issues": "not-a-list"}'
        self.write_raw(corrupt)
        completed = run_cli(
            "update", str(self.root), "--patch", str(patch_file), "--expected", "0"
        )
        self.assertNotEqual(completed.returncode, 0)
        error = json.loads(completed.stderr.decode("utf-8"))["error"]
        self.assertIn("损坏", error)
        self.assertEqual(self.path.read_bytes(), corrupt)
        self.assertEqual(self.temp_files(), [])


if __name__ == "__main__":
    unittest.main()
